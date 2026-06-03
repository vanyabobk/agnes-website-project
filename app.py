# -*- coding: utf-8 -*-
"""
=========================================================================
 БЭКЕНД (серверная часть)
 Подсистема автоматизированного оформления заявок и расчёта стоимости
 услуг ресторана ООО "Агнес" (г. Санкт-Петербург).

 Технологический стек:
   * Python 3
   * Flask        — лёгкий веб-фреймворк (маршруты, шаблоны, JSON-API)
   * SQLite       — встраиваемая СУБД (файл restaurant.db, без сервера БД)

 Запуск:
   python app.py
 Затем открыть в браузере: http://127.0.0.1:5000
=========================================================================
"""

import os
import re
import sqlite3
from functools import wraps
from datetime import date, datetime

from flask import (Flask, g, render_template, request, jsonify,
                   session, redirect, url_for)

# ---------------------------------------------------------------------
#  Базовые пути. BASE_DIR — папка, где лежит этот файл; от неё строим
#  пути к базе данных и SQL-схеме, чтобы приложение работало из любого
#  каталога запуска.
# ---------------------------------------------------------------------
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, 'restaurant.db')        # файл базы данных
SCHEMA_PATH = os.path.join(BASE_DIR, 'schema.sql')       # скрипт создания таблиц

app = Flask(__name__)

# Секретный ключ нужен Flask для подписи cookie-сессии (авторизация админа).
# В реальном проекте задаётся через переменную окружения; здесь — значение
# по умолчанию для удобства запуска дипломного проекта.
app.secret_key = os.environ.get('SECRET_KEY', 'agnes-secret-key-change-me')

# Пароль администратора. По умолчанию 'admin'; можно переопределить через
# переменную окружения ADMIN_PASSWORD, не трогая код.
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'admin')

# Допустимые статусы заявки. Менять статус можно только на один из них —
# это защищает базу от произвольных значений, присланных из браузера.
ALLOWED_STATUSES = ('Новая', 'В обработке', 'Подтверждена', 'Отменена')


def login_required(view):
    """Декоратор: пускает дальше только авторизованного администратора.

    Если в сессии нет отметки is_admin — для обычных страниц делаем
    перенаправление на форму входа, а для API-запросов возвращаем 401
    (чтобы JavaScript мог корректно обработать отказ).
    """
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('is_admin'):
            if request.path.startswith('/api/'):
                return jsonify({'success': False, 'error': 'Требуется авторизация.'}), 401
            return redirect(url_for('admin_login', next=request.path))
        return view(*args, **kwargs)
    return wrapped


# =====================================================================
#  БЛОК 1. РАБОТА С БАЗОЙ ДАННЫХ
# =====================================================================

def get_db():
    """Возвращает соединение с БД для текущего запроса.

    Соединение кэшируется в объекте `g` (контекст запроса Flask), поэтому
    в рамках одного HTTP-запроса используется одно и то же подключение.
    row_factory = sqlite3.Row позволяет обращаться к колонкам по имени
    (например, row['price']), что делает код читаемее.
    """
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')  # включаем контроль внешних ключей
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    """Закрывает соединение с БД после завершения обработки запроса."""
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    """Создаёт таблицы и наполняет справочник услуг.

    Выполняет SQL-скрипт schema.sql. Так как в нём используются
    конструкции IF NOT EXISTS и INSERT OR IGNORE, функцию безопасно
    вызывать при каждом старте приложения.
    """
    connection = sqlite3.connect(DB_PATH)
    with open(SCHEMA_PATH, 'r', encoding='utf-8') as f:
        connection.executescript(f.read())
    _run_migrations(connection)
    connection.commit()
    connection.close()


def _run_migrations(connection):
    """Бережно дополняет схему уже существующей базы данных.

    CREATE TABLE IF NOT EXISTS не добавляет новые столбцы в уже созданную
    таблицу. Поэтому для базы, созданной более ранней версией приложения,
    мы вручную проверяем наличие столбца `occasion` (повод мероприятия) и
    при необходимости добавляем его через ALTER TABLE. Это безопасно при
    каждом старте: если столбец уже есть — ничего не делаем.
    """
    columns = [row[1] for row in connection.execute('PRAGMA table_info(applications)')]
    if 'occasion' not in columns:
        connection.execute("ALTER TABLE applications ADD COLUMN occasion TEXT DEFAULT ''")


# =====================================================================
#  БЛОК 2. БИЗНЕС-ЛОГИКА (расчёт стоимости)
# =====================================================================

def _max_event_date(today):
    """Возвращает самую позднюю допустимую дату банкета — ровно 2 года
    от переданной даты. 29 февраля корректно «сдвигаем» на 28-е, чтобы
    не получить несуществующую дату.
    """
    try:
        return today.replace(year=today.year + 2)
    except ValueError:
        return today.replace(year=today.year + 2, day=28)


def load_services():
    """Загружает активные услуги и группирует их по категориям.

    Возвращает кортеж (menus, extras) — два списка услуг, готовые для
    передачи в HTML-шаблон. Залы (категория 'hall') больше не выбираются:
    у ресторана один зал, и все банкеты проходят именно в нём, поэтому
    аренда зала не входит в смету.
    """
    db = get_db()
    rows = db.execute(
        'SELECT * FROM services WHERE is_active = 1 ORDER BY category, price'
    ).fetchall()

    menus = [r for r in rows if r['category'] == 'menu']
    extras = [r for r in rows if r['category'] == 'extra']
    return menus, extras


def _build_item(service, guests):
    """Формирует одну позицию сметы по выбранной услуге.

    Логика количества зависит от типа цены:
      * 'per_guest' — услуга считается на каждого гостя (меню),
                      поэтому quantity = число гостей;
      * 'fixed'     — фиксированная цена за услугу (зал, торт и т.д.),
                      поэтому quantity = 1.
    """
    if service['price_type'] == 'per_guest':
        quantity = guests
    else:
        quantity = 1

    line_total = service['price'] * quantity
    return {
        'service_id': service['id'],
        'service_name': service['name'],
        'unit_price': service['price'],
        'price_type': service['price_type'],
        'quantity': quantity,
        'line_total': line_total,
    }


def calculate_order(menu_code, extra_codes, guests):
    """Рассчитывает смету заявки НА СЕРВЕРЕ — это авторитетный расчёт.

    Цены берутся напрямую из базы данных по кодам услуг, а не из данных,
    присланных клиентом. Это защищает систему от подмены цен на стороне
    браузера (клиент сообщает только ЧТО выбрал, но не СКОЛЬКО это стоит).

    Зал в расчёт не входит: у ресторана один зал и его аренда не тарифицируется
    отдельно. В смете учитываются только меню и дополнительные услуги.

    Возвращает кортеж (items, total, errors):
      * items  — список позиций сметы,
      * total  — итоговая сумма,
      * errors — список текстовых ошибок (если выбранные услуги не найдены).
    """
    db = get_db()
    items = []
    errors = []

    # --- Меню (обязательно) ---
    menu = db.execute(
        "SELECT * FROM services WHERE code = ? AND category = 'menu' AND is_active = 1",
        (menu_code,)
    ).fetchone()
    if menu is None:
        errors.append('Выбран несуществующий вариант меню.')
    else:
        items.append(_build_item(menu, guests))

    # --- Дополнительные услуги (необязательны, может быть несколько) ---
    for code in extra_codes:
        extra = db.execute(
            "SELECT * FROM services WHERE code = ? AND category = 'extra' AND is_active = 1",
            (code,)
        ).fetchone()
        if extra is not None:
            items.append(_build_item(extra, guests))

    total = sum(item['line_total'] for item in items)
    return items, total, errors


# =====================================================================
#  БЛОК 3. МАРШРУТЫ (HTTP-эндпоинты)
# =====================================================================

@app.route('/')
def index():
    """Главная страница — форма-калькулятор.

    Сервер загружает услуги из БД и передаёт их в шаблон index.html.
    Благодаря этому цены хранятся в одном месте (в базе) и автоматически
    попадают и на страницу, и в расчёт.
    """
    menus, extras = load_services()
    return render_template('index.html', menus=menus, extras=extras)


@app.route('/api/applications', methods=['POST'])
def create_application():
    """Приём заявки (POST). Принимает JSON, проверяет данные, считает
    стоимость на сервере и сохраняет заявку со статусом «Новая».

    Ожидаемый формат тела запроса (JSON):
    {
        "customer_name":  "Иван Иванов",
        "customer_phone": "+7 999 123-45-67",
        "event_date":     "2026-07-15",
        "guests_count":   50,
        "menu_code":      "menu_standard",
        "extra_codes":    ["extra_cake", "extra_decor"],
        "occasion":       "Свадьба",
        "comment":        "Юбилей, нужна детская зона"
    }
    """
    data = request.get_json(silent=True) or {}

    # --- 3.1 Извлечение и нормализация полей ---
    name = (data.get('customer_name') or '').strip()
    phone = (data.get('customer_phone') or '').strip()
    occasion = (data.get('occasion') or '').strip()
    event_date_str = (data.get('event_date') or '').strip()
    menu_code = (data.get('menu_code') or '').strip()
    extra_codes = data.get('extra_codes') or []
    comment = (data.get('comment') or '').strip()

    # --- 3.2 Валидация входных данных ---
    errors = []

    if not name:
        errors.append('Укажите имя.')
    # Телефон: оставляем только цифры и убираем код страны (7 или 8),
    # после чего номер обязан содержать ровно 10 цифр (формат России).
    phone_digits = re.sub(r'\D', '', phone)
    if phone_digits.startswith('7') or phone_digits.startswith('8'):
        phone_digits = phone_digits[1:]
    if not phone:
        errors.append('Укажите контактный телефон.')
    elif len(phone_digits) != 10:
        errors.append('Телефон должен содержать ровно 10 цифр (после +7).')
    if not occasion:
        errors.append('Выберите повод мероприятия.')
    elif len(occasion) > 80:
        errors.append('Слишком длинное описание повода (до 80 символов).')

    # Количество гостей: должно быть целым положительным числом
    try:
        guests = int(data.get('guests_count'))
    except (TypeError, ValueError):
        guests = 0
    if guests < 1:
        errors.append('Количество гостей должно быть больше нуля.')

    # Дата банкета: корректный формат, не в прошлом и не далее чем на 2 года вперёд
    try:
        event_date = datetime.strptime(event_date_str, '%Y-%m-%d').date()
        today = date.today()
        if event_date < today:
            errors.append('Дата банкета не может быть в прошлом.')
        elif event_date > _max_event_date(today):
            errors.append('Дату банкета можно выбрать не далее чем на 2 года вперёд.')
    except ValueError:
        errors.append('Укажите корректную дату банкета.')

    if not menu_code:
        errors.append('Выберите вариант меню.')

    # Если уже есть ошибки заполнения — не продолжаем
    if errors:
        return jsonify({'success': False, 'errors': errors}), 400

    # --- 3.3 Серверный расчёт сметы (авторитетный) ---
    items, total, calc_errors = calculate_order(menu_code, extra_codes, guests)
    if calc_errors:
        return jsonify({'success': False, 'errors': calc_errors}), 400

    # --- 3.4 Сохранение заявки и её позиций в БД (в одной транзакции) ---
    db = get_db()
    cursor = db.execute(
        """INSERT INTO applications
               (customer_name, customer_phone, occasion, event_date, guests_count,
                total_cost, status, comment)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (name, phone, occasion, event_date_str, guests, total, 'Новая', comment)
    )
    application_id = cursor.lastrowid

    for item in items:
        db.execute(
            """INSERT INTO application_items
                   (application_id, service_id, service_name,
                    unit_price, quantity, line_total)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (application_id, item['service_id'], item['service_name'],
             item['unit_price'], item['quantity'], item['line_total'])
        )

    db.commit()  # фиксируем транзакцию: заявка + все позиции сохраняются вместе

    # --- 3.5 Ответ клиенту ---
    return jsonify({
        'success': True,
        'application_id': application_id,
        'status': 'Новая',
        'total': total,
        'message': f'Заявка №{application_id} успешно создана!'
    }), 201


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Форма входа в панель администратора.

    При POST сверяет введённый пароль с ADMIN_PASSWORD. При успехе ставит
    в сессию отметку is_admin и перенаправляет на запрошенную страницу
    (параметр next) либо в саму панель.
    """
    error = None
    if request.method == 'POST':
        password = request.form.get('password') or ''
        if password == ADMIN_PASSWORD:
            session['is_admin'] = True
            next_url = request.args.get('next')
            # Разрешаем редирект только на внутренние пути (защита от open redirect)
            if not next_url or not next_url.startswith('/'):
                next_url = url_for('admin')
            return redirect(next_url)
        error = 'Неверный пароль. Попробуйте ещё раз.'
    return render_template('login.html', error=error)


@app.route('/admin/logout')
def admin_logout():
    """Выход из панели администратора — очищает отметку в сессии."""
    session.pop('is_admin', None)
    return redirect(url_for('admin_login'))


@app.route('/admin')
@login_required
def admin():
    """Простая страница администратора для демонстрации сохранённых заявок.

    Не входит в обязательный функционал, но удобна для защиты диплома:
    наглядно показывает, что заявки действительно попадают в базу данных.
    """
    db = get_db()
    applications = db.execute(
        'SELECT * FROM applications ORDER BY created_at DESC'
    ).fetchall()

    # Для каждой заявки подгружаем её позиции (состав сметы)
    result = []
    for app_row in applications:
        items = db.execute(
            'SELECT * FROM application_items WHERE application_id = ?',
            (app_row['id'],)
        ).fetchall()
        result.append({'app': app_row, 'items': items})

    return render_template('admin.html', applications=result, statuses=ALLOWED_STATUSES)


@app.route('/api/applications/<int:app_id>/status', methods=['POST'])
@login_required
def update_application_status(app_id):
    """Меняет статус заявки (например, «Новая» → «В обработке» → «Подтверждена»).

    Принимает JSON {"status": "..."}. Новый статус обязан входить в
    список ALLOWED_STATUSES — иначе запрос отклоняется. Так администратор
    может «открывать» заявку в работу, подтверждать или отменять её.
    """
    data = request.get_json(silent=True) or {}
    new_status = (data.get('status') or '').strip()

    if new_status not in ALLOWED_STATUSES:
        return jsonify({'success': False, 'error': 'Недопустимый статус.'}), 400

    db = get_db()
    row = db.execute('SELECT id FROM applications WHERE id = ?', (app_id,)).fetchone()
    if row is None:
        return jsonify({'success': False, 'error': 'Заявка не найдена.'}), 404

    db.execute('UPDATE applications SET status = ? WHERE id = ?', (new_status, app_id))
    db.commit()
    return jsonify({'success': True, 'status': new_status})


@app.route('/api/applications/<int:app_id>', methods=['DELETE'])
@login_required
def delete_application(app_id):
    """Полностью удаляет заявку вместе с её позициями сметы.

    Позиции (application_items) удаляются автоматически благодаря
    ON DELETE CASCADE во внешнем ключе. Перед удалением убеждаемся, что
    заявка существует, чтобы вернуть корректный код ответа.
    """
    db = get_db()
    row = db.execute('SELECT id FROM applications WHERE id = ?', (app_id,)).fetchone()
    if row is None:
        return jsonify({'success': False, 'error': 'Заявка не найдена.'}), 404

    db.execute('DELETE FROM applications WHERE id = ?', (app_id,))
    db.commit()
    return jsonify({'success': True})


# =====================================================================
#  ТОЧКА ВХОДА
# =====================================================================
if __name__ == '__main__':
    init_db()                       # создаём таблицы и наполняем справочник при старте
    app.run(debug=True)             # запускаем сервер разработки (http://127.0.0.1:5000)
