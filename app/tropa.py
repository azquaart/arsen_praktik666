"""Каталог магазина туристического снаряжения «Тропа»."""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import sqlite3
import sys
import tkinter as tk
from tkinter import messagebox, ttk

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
SELECT products.name, products.image_file, categories.name, manufacturers.name,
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


def load_catalog(database: Path) -> list[Product]:
    previous_month = date(TRAINING_DATE.year, TRAINING_DATE.month - 1, 1)
    periods = {'previous_month': previous_month.isoformat(), 'training_date': TRAINING_DATE.isoformat()}
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        return [Product(*row) for row in connection.execute(CATALOG_QUERY, periods)]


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

        header = tk.Frame(self, background=WHITE, padx=27, pady=17)
        header.pack(fill='x')
        self.logo = load_image(ASSETS / 'logo.png', (171, 62))
        tk.Label(header, image=self.logo, background=WHITE, borderwidth=0).pack(side='left', padx=(0, 25))
        tk.Label(header, text='Каталог туристического снаряжения', font=('Arial', 21, 'bold'),
                 background=WHITE, foreground=TEXT).pack(side='left')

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
        self.bind('<Down>', lambda _event: self.canvas.yview_scroll(1, 'units'))
        self.bind('<Up>', lambda _event: self.canvas.yview_scroll(-1, 'units'))
        self.bind('<Next>', lambda _event: self.canvas.yview_scroll(1, 'pages'))
        self.bind('<Prior>', lambda _event: self.canvas.yview_scroll(-1, 'pages'))

        database = APP_HOME / 'database.sqlite'
        if not database.is_file():
            database = APP_HOME.parent / 'database.sqlite'
        products = load_catalog(database)
        if not products:
            tk.Label(self.list_frame, text='В каталоге пока нет товаров.', background=WHITE,
                     foreground=TEXT, pady=24).pack(fill='x')
        for product in products:
            self.add_product(product)

    def resize_scroll_region(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def scroll(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(-int(event.delta / 120) * 3, 'units')

    def add_product(self, product: Product) -> None:
        card = tk.Frame(self.list_frame, background=product.color, padx=14, pady=12)
        card.pack(fill='x', pady=(0, 10), padx=(0, 9))
        card.grid_columnconfigure(1, weight=1)

        image_file = Path(product.image_file).name if product.image_file else ''
        if image_file not in self.images:
            try:
                self.images[image_file] = load_image(ASSETS / 'Images' / image_file, (144, 98))
            except (OSError, ValueError):
                self.images[image_file] = load_image(ASSETS / 'picture.png', (144, 98))
        photo = tk.Label(card, image=self.images[image_file], background=WHITE, borderwidth=0)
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

