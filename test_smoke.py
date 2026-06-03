# -*- coding: utf-8 -*-
"""Сквозной автотест подсистемы. Результат пишется в _test_report.txt (UTF-8),
чтобы не упираться в кодировку консоли Windows (cp1252)."""
import json
import app as application

out = []
def log(msg):
    out.append(str(msg))

# Готовим БД и тестовый клиент Flask (реальный HTTP не нужен)
application.init_db()
client = application.app.test_client()

# 1) Главная страница отдаётся (код 200) и содержит карточки услуг.
#    Залы убраны из формы — проверяем, что выбора зала больше нет, а меню есть.
r = client.get('/')
log(f"[1] GET /            -> {r.status_code}")
html = r.get_data(as_text=True)
log(f"    'Премиум меню' на странице: {'Премиум меню' in html}")
log(f"    выбора зала на странице НЕТ: {'Выберите зал' not in html}")

# 2) Корректная заявка: стандарт меню (3500/гость) x 40 + торт (4000) + оформление (12000)
#    Зал в смету НЕ входит. Ожидаемая сумма: 3500*40 + 4000 + 12000 = 156000
payload = {
    "customer_name": "Иван Тестовый",
    "customer_phone": "+7 999 123-45-67",
    "occasion": "Свадьба",
    "event_date": "2026-12-31",
    "guests_count": 40,
    "menu_code": "menu_standard",
    "extra_codes": ["extra_cake", "extra_decor"],
    "comment": "Юбилей"
}
r = client.post('/api/applications', json=payload)
data = r.get_json()
log(f"[2] POST заявка      -> {r.status_code}")
log(f"    success={data.get('success')}, total={data.get('total')}, ожидалось=156000")
log(f"    РАСЧЁТ ВЕРНЫЙ: {data.get('total') == 156000}")
log(f"    статус заявки: {data.get('status')}")
app_id = data.get('application_id')

# 3) Валидация телефона: меньше 10 цифр номера отклоняется (формат России).
bad = dict(payload); bad['customer_phone'] = '+7 999 123'
r = client.post('/api/applications', json=bad)
log(f"[3] POST короткий тел -> {r.status_code} (ожидалось 400)")
log(f"    ошибки: {r.get_json().get('errors')}")

# 4) Валидация: дата в прошлом, а также дата дальше чем на 2 года вперёд
past = dict(payload); past['event_date'] = '2020-01-01'
r = client.post('/api/applications', json=past)
log(f"[4] POST прошлая дата -> {r.status_code} (ожидалось 400)")
log(f"    ошибки: {r.get_json().get('errors')}")
far = dict(payload)
far['event_date'] = (application.date.today().replace(year=application.date.today().year + 3)).isoformat()
r = client.post('/api/applications', json=far)
log(f"[4b] POST дата +3 года -> {r.status_code} (ожидалось 400)")
log(f"    ошибки: {r.get_json().get('errors')}")

# 5) Валидация: пустое имя и 0 гостей
empty = dict(payload); empty['customer_name'] = ''; empty['guests_count'] = 0
r = client.post('/api/applications', json=empty)
log(f"[5] POST пустые поля  -> {r.status_code} (ожидалось 400)")
log(f"    ошибки: {r.get_json().get('errors')}")

# 6) Проверяем, что заявка реально сохранена в БД вместе с позициями
con = application.sqlite3.connect(application.DB_PATH)
con.row_factory = application.sqlite3.Row
row = con.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
items = con.execute("SELECT * FROM application_items WHERE application_id=?", (app_id,)).fetchall()
log(f"[6] Заявка #{app_id} в БД: статус='{row['status']}', total={row['total_cost']}")
log(f"    позиций сметы сохранено: {len(items)} (ожидалось 3)")
for it in items:
    log(f"      - {it['service_name']}: {it['quantity']} x {it['unit_price']} = {it['line_total']}")
con.close()

# 7) Авторизация: без входа админка недоступна, API возвращает 401
r = client.get('/admin')
log(f"[7] GET /admin без входа -> {r.status_code} (ожидался редирект 302 на логин)")
r = client.delete(f'/api/applications/{app_id}')
log(f"    DELETE без входа     -> {r.status_code} (ожидалось 401)")
# Неверный пароль не пускает
r = client.post('/admin/login', data={'password': 'wrong'})
log(f"    вход с неверным паролем: текст ошибки виден = {('Неверный пароль' in r.get_data(as_text=True))}")
# Верный пароль — пускает (сессия сохраняется в test_client)
r = client.post('/admin/login', data={'password': 'admin'}, follow_redirects=True)
logged_in = 'Иван Тестовый' in r.get_data(as_text=True)
log(f"    вход с верным паролем -> {r.status_code}, заявки видны: {logged_in}")

# 8) Смена статуса заявки: корректный статус принимается, мусорный — отклоняется
r = client.post(f'/api/applications/{app_id}/status', json={'status': 'Подтверждена'})
log(f"[8] POST статус (ок) -> {r.status_code} (ожидалось 200), новый статус: {r.get_json().get('status')}")
r = client.post(f'/api/applications/{app_id}/status', json={'status': 'ВзломанныйСтатус'})
log(f"    POST статус (мусор) -> {r.status_code} (ожидалось 400)")

# 9) Удаление заявки: позиции сметы должны удалиться каскадом
r = client.delete(f'/api/applications/{app_id}')
log(f"[9] DELETE заявка    -> {r.status_code} (ожидалось 200), success={r.get_json().get('success')}")
con = application.sqlite3.connect(application.DB_PATH)
gone = con.execute("SELECT COUNT(*) FROM applications WHERE id=?", (app_id,)).fetchone()[0]
items_gone = con.execute("SELECT COUNT(*) FROM application_items WHERE application_id=?", (app_id,)).fetchone()[0]
con.close()
log(f"    заявка удалена: {gone == 0}, позиции удалены каскадом: {items_gone == 0}")
r = client.delete(f'/api/applications/{app_id}')
log(f"    повторное DELETE -> {r.status_code} (ожидалось 404)")

log("\n=== ВСЕ ПРОВЕРКИ ЗАВЕРШЕНЫ ===")

with open('_test_report.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(out))
