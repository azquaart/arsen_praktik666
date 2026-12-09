"""Каталог магазина туристического снаряжения «Тропа»."""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import sqlite3
import sys
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from PIL import Image, ImageOps, ImageTk


APP_HOME = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
ASSETS = APP_HOME / 'assets'
TRAINING_DATE = date(2027, 6, 1)

WHITE = '#FFFFFF'
PALE_GREEN = '#E5F1EA'
GREEN = '#24684D'
LOW_STOCK = '#FFC5AD'
TEXT = '#182F25'
SECONDARY = '#415A4E'

CATALOG_QUERY = """
WITH availability AS (
    SELECT product_id, SUM(available_quantity) AS available_quantity
    FROM stock_items
    GROUP BY product_id
),
     recently_ordered AS (
    SELECT DISTINCT stock_items.product_id
    FROM order_items
    JOIN orders ON orders.order_number = order_items.order_number
    JOIN stock_items ON stock_items.stock_item_id = order_items.stock_item_id
    WHERE orders.order_date >= :previous_month AND orders.order_date < :training_date
)
SELECT products.product_id, products.description,
       products.name, products.image_file, categories.name, manufacturers.name,
       products.material, products.base_price_kopecks,
       COALESCE(availability.available_quantity, 0),
       recently_ordered.product_id IS NULL
FROM products
JOIN subcategories ON subcategories.subcategory_id = products.subcategory_id
JOIN categories ON categories.category_id = subcategories.category_id
JOIN manufacturers ON manufacturers.manufacturer_id = products.manufacturer_id
LEFT JOIN availability ON availability.product_id = products.product_id
LEFT JOIN recently_ordered ON recently_ordered.product_id = products.product_id
ORDER BY products.sku
"""


@dataclass(frozen=True)
class Product:
    product_id: int
    description: str
    name: str
    image_file: str | None
    category: str
    manufacturer: str
    material: str
    base_price_kopecks: int
    available_quantity: int
    discounted: bool

    @property
    def price_kopecks(self) -> int:
        if self.discounted:
            # 75% базовой цены с округлением половины копейки вверх.
            return (self.base_price_kopecks * 75 + 50) // 100
        return self.base_price_kopecks

    @property
    def availability(self) -> str:
        return 'много' if self.available_quantity > 5 else 'мало'

    @property
    def color(self) -> str:
        return LOW_STOCK if self.available_quantity <= 3 else PALE_GREEN


def query_catalog(connection: sqlite3.Connection) -> list[Product]:
    previous_month = date(TRAINING_DATE.year, TRAINING_DATE.month - 1, 1)
    periods = {'previous_month': previous_month.isoformat(), 'training_date': TRAINING_DATE.isoformat()}
    return [Product(*row) for row in connection.execute(CATALOG_QUERY, periods)]


def connect(database: Path, mode: str = 'ro') -> sqlite3.Connection:
    return sqlite3.connect(database.resolve().as_uri() + '?mode=' + mode, uri=True)


def load_catalog(database: Path) -> list[Product]:
    with closing(connect(database)) as connection:
        return query_catalog(connection)


@dataclass(frozen=True)
class CartItem:
    product: Product
    variant: str
    quantity: int


def place_order(database: Path, customer_id: int, cart: dict[int, CartItem]) -> int:
    if not cart:
        raise ValueError('Добавьте в заказ хотя бы одну позицию.')
    with closing(connect(database, 'rw')) as connection, connection:
        connection.execute('PRAGMA foreign_keys = ON')
        # Остаток проверяется и изменяется в одной транзакции с сохранением заказа.
        connection.execute('BEGIN IMMEDIATE')
        prices = {product.product_id: product.price_kopecks for product in query_catalog(connection)}
        order = connection.execute(
            'INSERT INTO orders (order_date, customer_id) VALUES (?, ?)',
            (TRAINING_DATE.isoformat(), customer_id),
        ).lastrowid
        for stock_id, item in cart.items():
            changed = connection.execute(
                'UPDATE stock_items SET available_quantity = available_quantity - ? '
                'WHERE stock_item_id = ? AND product_id = ? AND available_quantity >= ? AND ? > 0',
                (item.quantity, stock_id, item.product.product_id, item.quantity, item.quantity),
            )
            if changed.rowcount != 1:
                raise ValueError(f'Недостаточно товара «{item.product.name}» ({item.variant}). '
                                 'Измените количество или удалите позицию.')
            connection.execute(
                'INSERT INTO order_items (order_number, stock_item_id, quantity, unit_price_kopecks) '
                'VALUES (?, ?, ?, ?)',
                (order, stock_id, item.quantity, prices[item.product.product_id]),
            )
        return order


def currency(kopecks: int) -> str:
    rubles, remainder = divmod(kopecks, 100)
    return f'{rubles:,}'.replace(',', ' ') + f',{remainder:02d} ₽'


def load_image(path: Path, bounds: tuple[int, int]) -> ImageTk.PhotoImage:
    with Image.open(path) as source:
        image = ImageOps.contain(source.convert('RGBA'), bounds, Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(image)


class Catalog(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title('Тропа — Каталог туристического снаряжения')
        self.geometry('1050x735')
        self.minsize(820, 540)
        self.configure(background=WHITE)
        self.option_add('*Font', 'Arial 11')
        try:
            self.iconbitmap(default=str(ASSETS / 'app.ico'))
        except tk.TclError:
            pass
        self.images = {}
        self.cards = []
        self.user_id = None
        self.cart: dict[int, CartItem] = {}
        self.database = APP_HOME / 'database.sqlite'
        if not self.database.is_file():
            self.database = APP_HOME.parent / 'database.sqlite'
        self.products = load_catalog(self.database)

        header = tk.Frame(self, background=WHITE, padx=27, pady=17)
        header.pack(fill='x')
        self.logo = load_image(ASSETS / 'logo.png', (171, 62))
        tk.Label(header, image=self.logo, background=WHITE, borderwidth=0).pack(side='left', padx=(0, 25))
        tk.Label(header, text='Каталог снаряжения', font=('Arial', 20, 'bold'),
                 background=WHITE, foreground=TEXT).pack(side='left')
        account = tk.Frame(header, background=WHITE)
        account.pack(side='right')
        self.account_name = ttk.Label(account, background=WHITE)
        self.account_name.pack(anchor='e')
        self.login_button = ttk.Button(account, text='Войти', command=self.toggle_login)
        self.login_button.pack(anchor='e')

        self.filters = ttk.Frame(self, padding=(24, 0, 24, 12))
        ttk.Label(self.filters, text='Поиск').pack(side='left')
        self.search = tk.StringVar()
        ttk.Entry(self.filters, textvariable=self.search, width=24).pack(side='left', padx=(6, 12))
        self.category = tk.StringVar(value='Все категории')
        with closing(connect(self.database)) as connection:
            categories = [row[0] for row in connection.execute('SELECT name FROM categories')]
        ttk.Combobox(self.filters, values=['Все категории', *sorted(categories)],
                     textvariable=self.category, state='readonly', width=22).pack(side='left', padx=(0, 12))
        self.sort = tk.StringVar(value='По умолчанию')
        ttk.Combobox(self.filters, values=('По умолчанию', 'Цена по возрастанию', 'Цена по убыванию'),
                     textvariable=self.sort, state='readonly', width=22).pack(side='left')
        self.cart_button = ttk.Button(self.filters, text='Корзина', command=self.show_cart)
        self.cart_button.pack(side='right')

        container = tk.Frame(self, background=WHITE)
        container.pack(fill='both', expand=True, padx=(24, 18), pady=(0, 16))
        self.canvas = tk.Canvas(container, background=WHITE, highlightthickness=0, yscrollincrement=24)
        scrollbar = ttk.Scrollbar(container, orient='vertical', command=self.canvas.yview)
        scrollbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.list_frame = tk.Frame(self.canvas, background=WHITE)
        list_window = self.canvas.create_window((0, 0), window=self.list_frame, anchor='nw')
        self.canvas.bind('<Configure>', lambda event: self.canvas.itemconfigure(list_window, width=event.width))
        self.list_frame.bind('<Configure>', self.resize_scroll_region)
        self.bind('<MouseWheel>', self.scroll)
        for variable in (self.search, self.category, self.sort):
            variable.trace_add('write', self.render_catalog)
        self.render_catalog()

    def render_catalog(self, *_change) -> None:
        for widget in self.list_frame.winfo_children():
            widget.destroy()
        self.cards.clear()
        products = self.products
        if self.user_id is not None:
            search = self.search.get().strip().casefold()
            category = self.category.get()
            products = [
                product for product in products
                if (category == 'Все категории' or product.category == category)
                and (search in product.name.casefold() or search in product.description.casefold())
            ]
            sort = self.sort.get()
            if sort != 'По умолчанию':
                products.sort(key=lambda product: product.price_kopecks, reverse=sort == 'Цена по убыванию')
        if not products:
            tk.Label(self.list_frame, text='Товары не найдены.', background=WHITE,
                     foreground=TEXT, pady=24).pack(fill='x')
        for product in products:
            self.add_product(product)
        self.canvas.yview_moveto(0)

    def toggle_login(self) -> None:
        if self.user_id is not None:
            if self.cart and not messagebox.askyesno('Выход', 'Очистить корзину и выйти?', parent=self):
                return
            self.user_id = None
            self.cart.clear()
            self.update_cart_count()
            self.login_button.configure(text='Войти')
            self.account_name.configure(text='')
            self.filters.pack_forget()
            self.search.set('')
            self.category.set('Все категории')
            self.sort.set('По умолчанию')
            return
        login = simpledialog.askstring('Вход в Тропу', 'Введите логин', parent=self)
        if login is None:
            return
        try:
            with closing(connect(self.database)) as connection:
                account = connection.execute(
                    'SELECT user_id, last_name, first_name, middle_name FROM users WHERE login = ?',
                    (login.strip(),),
                ).fetchone()
        except sqlite3.Error as error:
            messagebox.showerror('Ошибка чтения базы', str(error), parent=self)
            return
        if account is None:
            messagebox.showwarning('Логин не найден', 'Проверьте логин и попробуйте войти снова.', parent=self)
            return
        self.user_id, *name = account
        self.account_name.configure(text=' '.join(name))
        self.login_button.configure(text='Выйти')
        self.filters.pack(fill='x', before=self.canvas.master)
        self.render_catalog()

    def update_cart_count(self) -> None:
        self.cart_button.configure(text=f'Корзина ({sum(item.quantity for item in self.cart.values())})')

    def dialog(self, title: str) -> tk.Toplevel:
        window = tk.Toplevel(self, background=WHITE, padx=20, pady=16)
        window.title(title)
        window.transient(self)
        window.grab_set()
        window.bind('<Escape>', lambda _event: window.destroy())
        return window

    def show_product(self, product: Product) -> None:
        if self.user_id is None:
            return
        try:
            with closing(connect(self.database)) as connection:
                variants = connection.execute(
                    'SELECT stock_item_id, name, available_quantity FROM stock_items '
                    'JOIN variants USING (variant_id) WHERE product_id = ? ORDER BY stock_item_id',
                    (product.product_id,),
                ).fetchall()
        except sqlite3.Error as error:
            messagebox.showerror('Ошибка чтения базы', str(error), parent=self)
            return
        window = self.dialog(product.name)
        ttk.Label(window, text=f'{product.manufacturer} | {product.name}',
                  font=('Arial', 16, 'bold'), background=WHITE).pack(anchor='w')
        ttk.Label(window, image=self.product_image(product), background=WHITE).pack(anchor='w', pady=8)
        ttk.Label(window, text=f'{product.category} • {currency(product.price_kopecks)}\n'
                  f'Материал: {product.material}\n{product.description}',
                  wraplength=480, background=WHITE).pack(anchor='w', pady=(0, 10))
        labels = [f'{name} ({stock} шт.)' for _, name, stock in variants]
        selection = ttk.Combobox(window, values=labels, state='readonly', width=36)
        selection.pack(anchor='w')
        if variants:
            selection.current(next((index for index, row in enumerate(variants) if row[2]), 0))
        amount = tk.StringVar(value='1')
        ttk.Label(window, text='Количество', background=WHITE).pack(anchor='w', pady=(10, 0))
        ttk.Entry(window, textvariable=amount, width=8).pack(anchor='w')

        def add() -> None:
            index = selection.current()
            if index < 0:
                return
            stock_id, name, stock = variants[index]
            try:
                quantity = int(amount.get())
            except ValueError:
                quantity = 0
            current = self.cart.get(stock_id)
            maximum = stock - (current.quantity if current else 0)
            if not 1 <= quantity <= maximum:
                messagebox.showwarning('Проверьте количество',
                                       f'Можно добавить ещё {max(0, maximum)} шт. '
                                       'Введите целое положительное количество в пределах остатка.', parent=window)
                return
            self.cart[stock_id] = CartItem(product, name, quantity + (current.quantity if current else 0))
            self.update_cart_count()
            window.destroy()

        controls = ttk.Frame(window)
        controls.pack(anchor='e', pady=(14, 0))
        ttk.Button(controls, text='Назад', command=window.destroy).pack(side='left', padx=(0, 8))
        ttk.Button(controls, text='В корзину', command=add,
                   state='normal' if any(row[2] for row in variants) else 'disabled').pack(side='left')

    def show_cart(self) -> None:
        if self.user_id is None:
            return
        window = self.dialog('Тропа — Корзина')
        table = ttk.Treeview(window, columns=('product', 'variant', 'quantity', 'price'),
                             show='headings', selectmode='browse', height=8)
        for key, title, width in [('product', 'Товар', 260), ('variant', 'Исполнение', 120),
                                  ('quantity', 'Кол-во', 65), ('price', 'Цена за шт.', 110)]:
            table.heading(key, text=title)
            table.column(key, width=width)
        table.pack(fill='both', expand=True)
        summary = ttk.Label(window, background=WHITE)
        summary.pack(anchor='e', pady=10)

        def refresh() -> None:
            table.delete(*table.get_children())
            for stock_id, item in self.cart.items():
                table.insert('', 'end', iid=str(stock_id), values=(
                    item.product.name, item.variant, item.quantity, currency(item.product.price_kopecks)))
            total = sum(item.product.price_kopecks * item.quantity for item in self.cart.values())
            summary.configure(text=f'Итого: {currency(total)}')
            submit.configure(state='normal' if self.cart else 'disabled')

        def remove() -> None:
            if table.selection():
                del self.cart[int(table.selection()[0])]
                self.update_cart_count()
                refresh()

        def edit() -> None:
            if not table.selection():
                return
            stock_id = int(table.selection()[0])
            item = self.cart[stock_id]
            try:
                with closing(connect(self.database)) as connection:
                    row = connection.execute('SELECT available_quantity FROM stock_items WHERE stock_item_id = ?',
                                             (stock_id,)).fetchone()
            except sqlite3.Error as error:
                messagebox.showerror('Ошибка чтения базы', str(error), parent=window)
                return
            if not row or row[0] == 0:
                messagebox.showwarning('Товар закончился', 'Удалите позицию из корзины.', parent=window)
                return
            quantity = simpledialog.askinteger('Количество', f'Доступно {row[0]} шт.',
                                               initialvalue=item.quantity, minvalue=1, maxvalue=row[0], parent=window)
            if quantity is not None:
                self.cart[stock_id] = CartItem(item.product, item.variant, quantity)
                self.update_cart_count()
                refresh()

        def confirm() -> None:
            if not messagebox.askyesno('Подтверждение', 'Оформить заказ и списать товары из остатков?', parent=window):
                return
            try:
                order = place_order(self.database, self.user_id, self.cart)
            except (ValueError, sqlite3.Error) as error:
                messagebox.showerror('Заказ не оформлен', str(error), parent=window)
                return
            self.cart.clear()
            self.update_cart_count()
            window.destroy()
            try:
                self.products = load_catalog(self.database)
                self.render_catalog()
            except sqlite3.Error:
                messagebox.showwarning('Каталог не обновился',
                                       f'Заказ № {order} сохранён. Перезапустите приложение.', parent=self)
                return
            messagebox.showinfo('Заказ оформлен', f'Заказ № {order} сохранён.', parent=self)

        controls = ttk.Frame(window)
        controls.pack(fill='x')
        ttk.Button(controls, text='Назад', command=window.destroy).pack(side='left')
        ttk.Button(controls, text='Изменить количество', command=edit).pack(side='left', padx=8)
        ttk.Button(controls, text='Убрать позицию', command=remove).pack(side='left')
        submit = ttk.Button(controls, text='Подтвердить заказ', command=confirm)
        submit.pack(side='right')
        refresh()

    def resize_scroll_region(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def scroll(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(-int(event.delta / 120) * 3, 'units')

    def product_image(self, product: Product) -> ImageTk.PhotoImage:
        image_file = Path(product.image_file).name if product.image_file else ''
        if image_file not in self.images:
            try:
                self.images[image_file] = load_image(ASSETS / 'Images' / image_file, (144, 98))
            except (OSError, ValueError):
                self.images[image_file] = load_image(ASSETS / 'picture.png', (144, 98))
        return self.images[image_file]

    def add_product(self, product: Product) -> None:
        card = tk.Frame(self.list_frame, background=product.color, padx=14, pady=12)
        card.pack(fill='x', pady=(0, 10), padx=(0, 9))
        card.grid_columnconfigure(1, weight=1)

        photo = tk.Label(card, image=self.product_image(product), background=WHITE, borderwidth=0)
        photo.grid(row=0, column=0, rowspan=4, sticky='w', padx=(0, 16))

        title = tk.Label(card, text=f'{product.manufacturer} | {product.name}',
                         font=('Arial', 14, 'bold'), background=product.color, foreground=TEXT)
        title.grid(row=0, column=1, sticky='w', pady=(0, 3))
        details = (
            f'Категория: {product.category}',
            f'Количество: {product.availability} ({product.available_quantity} шт.)',
            f'Материал: {product.material}',
        )
        for row, detail in enumerate(details, 1):
            tk.Label(card, text=detail, background=product.color,
                     foreground=SECONDARY).grid(row=row, column=1, sticky='w')

        price = tk.Frame(card, background=product.color)
        price.grid(row=0, column=2, rowspan=4, sticky='e', padx=(12, 0))
        tk.Label(price, text=currency(product.price_kopecks), font=('Arial', 17, 'bold'),
                 background=product.color, foreground=GREEN).pack(anchor='e')
        if product.discounted:
            tk.Label(price, text='Скидка 25%', background=product.color,
                     foreground=SECONDARY).pack(anchor='e')
        if self.user_id is not None:
            ttk.Button(price, text='Открыть товар',
                       command=lambda: self.show_product(product)).pack(anchor='e', pady=(4, 0))
            for widget in (card, photo, title):
                widget.configure(cursor='hand2')
                widget.bind('<Button-1>', lambda _event: self.show_product(product))
        self.cards.append(card)


def main() -> None:
    try:
        app = Catalog()
    except (OSError, sqlite3.Error, tk.TclError) as error:
        window = tk._default_root
        if window is not None:
            window.withdraw()
        messagebox.showerror('Тропа — Ошибка запуска',
                             f'Не удалось открыть каталог. Проверьте файл database.sqlite и папку assets.\n\n{error}',
                             parent=window)
        if window is not None:
            window.destroy()
        return
    app.mainloop()


if __name__ == '__main__':
    main()

