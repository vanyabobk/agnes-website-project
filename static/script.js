/* =====================================================================
   КЛИЕНТСКАЯ ЛОГИКА (JavaScript)
   1) Выбор повода мероприятия (в т.ч. собственный вариант «Другое»).
   2) Динамический расчёт стоимости «на лету» при изменении выбора.
   3) Валидация и отправка заявки на сервер (POST /api/applications).

   Важно: расчёт на клиенте нужен только для мгновенного отклика
   интерфейса (UX). Окончательную, авторитетную сумму всё равно считает
   сервер при сохранении — клиенту нельзя доверять цены.
   ===================================================================== */

document.addEventListener('DOMContentLoaded', function () {

    // --- Ссылки на ключевые элементы страницы ---
    const form = document.getElementById('calc-form');
    const guestsInput = document.getElementById('guests');
    const summaryItems = document.getElementById('summary-items');
    const summaryTotal = document.getElementById('summary-total');
    const submitBtn = document.getElementById('submit-btn');
    const resultBox = document.getElementById('result');
    const phoneInput = document.getElementById('customer_phone');
    const eventDateInput = document.getElementById('event_date');
    const occWarning = document.getElementById('occ-warning');

    // Элементы выбора повода
    const occButtons = document.querySelectorAll('.occ');
    const occCustomWrap = document.getElementById('occ-custom');
    const occCustomInput = document.getElementById('occasion_custom');
    const occHidden = document.getElementById('occasion-value');     // скрытое поле с итоговым поводом
    const summaryOccasion = document.getElementById('summary-occasion');
    const summaryOccasionValue = document.getElementById('summary-occasion-value');

    /* =================================================================
       ВЫБОР ПОВОДА МЕРОПРИЯТИЯ
       ================================================================= */

    /** Обновляет блок повода в смете (справа). */
    function renderOccasion() {
        const value = occHidden.value.trim();
        if (value) {
            summaryOccasionValue.textContent = value;
            summaryOccasion.hidden = false;
        } else {
            summaryOccasion.hidden = true;
        }
    }

    /** Подсвечивает выбранную карточку повода. */
    function markSelected(button) {
        occButtons.forEach(function (b) { b.classList.remove('selected'); });
        if (button) button.classList.add('selected');
    }

    occButtons.forEach(function (button) {
        button.addEventListener('click', function () {
            const value = button.dataset.occasion;
            markSelected(button);

            if (value === 'other') {
                // «Другое» — раскрываем поле, пользователь вводит повод сам
                occCustomWrap.classList.add('open');
                occHidden.value = occCustomInput.value.trim();   // пока то, что уже введено (может быть пусто)
                setTimeout(function () { occCustomInput.focus(); }, 300);
            } else {
                // Готовый вариант — прячем поле ввода и сохраняем значение
                occCustomWrap.classList.remove('open');
                occCustomInput.value = '';
                occHidden.value = value;
            }
            renderOccasion();
        });
    });

    // При вводе собственного повода — обновляем скрытое значение и смету
    occCustomInput.addEventListener('input', function () {
        occHidden.value = occCustomInput.value.trim();
        renderOccasion();
    });

    /** Показывает/прячет предупреждение «выберите повод». */
    function setOccasionWarning(visible) {
        occWarning.hidden = !visible;
    }

    // Как только повод выбран — убираем предупреждение
    occButtons.forEach(function (button) {
        button.addEventListener('click', function () { setOccasionWarning(false); });
    });

    /* =================================================================
       ТЕЛЕФОН: код +7 фиксирован, далее ровно 10 цифр (формат России)
       ================================================================= */

    /** Из строки оставляет только цифры номера (без кода страны 7/8). */
    function phoneDigits(value) {
        let digits = (value || '').replace(/\D/g, '');
        // Отбрасываем ведущий код страны, чтобы остались 10 цифр номера
        if (digits.startsWith('7') || digits.startsWith('8')) {
            digits = digits.slice(1);
        }
        return digits.slice(0, 10);   // не больше 10 цифр
    }

    /** Форматирует 10 цифр в вид «+7 (912) 345-67-89». */
    function formatPhone(value) {
        const d = phoneDigits(value);
        let out = '+7';
        if (d.length > 0) out += ' (' + d.slice(0, 3);
        if (d.length >= 3) out += ')';
        if (d.length > 3) out += ' ' + d.slice(3, 6);
        if (d.length > 6) out += '-' + d.slice(6, 8);
        if (d.length > 8) out += '-' + d.slice(8, 10);
        return out;
    }

    // Маска вводится «на лету»: что бы пользователь ни печатал/вставлял,
    // в поле остаётся «+7 …» и не более 10 значащих цифр.
    phoneInput.addEventListener('input', function () {
        phoneInput.value = formatPhone(phoneInput.value);
    });
    // Защита от удаления префикса «+7 » клавишей Backspace в начале поля
    phoneInput.addEventListener('focus', function () {
        if (!phoneInput.value) phoneInput.value = '+7 ';
    });

    /* =================================================================
       РАСЧЁТ СМЕТЫ
       ================================================================= */

    /** Форматирование числа в денежный вид: 35000 -> "35 000 ₽". */
    function formatMoney(value) {
        return new Intl.NumberFormat('ru-RU').format(value) + ' ₽';
    }

    /** Собирает текущий выбор пользователя из формы. */
    function getSelection() {
        const menu = document.querySelector('input[name="menu"]:checked');
        const extras = Array.from(document.querySelectorAll('input[name="extra"]:checked'));
        const guests = parseInt(guestsInput.value, 10) || 0;
        return { menu, extras, guests };
    }

    /** Рассчитывает стоимость одной позиции по data-атрибутам элемента. */
    function calcLine(input, guests) {
        const price = parseFloat(input.dataset.price);
        const isPerGuest = input.dataset.priceType === 'per_guest';
        const quantity = isPerGuest ? guests : 1;
        return {
            name: input.dataset.name,
            quantity: quantity,
            isPerGuest: isPerGuest,
            unitPrice: price,
            lineTotal: price * quantity
        };
    }

    /** Главная функция пересчёта: перерисовывает смету и обновляет итог. */
    function recalc() {
        const { menu, extras, guests } = getSelection();

        const lines = [];
        if (menu) lines.push(calcLine(menu, guests));
        extras.forEach(function (extra) { lines.push(calcLine(extra, guests)); });

        summaryItems.innerHTML = '';
        let total = 0;

        lines.forEach(function (line) {
            total += line.lineTotal;
            const qtyText = line.isPerGuest
                ? `${line.quantity} чел. × ${formatMoney(line.unitPrice)}`
                : 'фикс.';

            const li = document.createElement('li');
            li.innerHTML =
                `<span class="item-name">${line.name}<br>` +
                `<span class="item-qty">${qtyText}</span></span>` +
                `<span class="item-sum">${formatMoney(line.lineTotal)}</span>`;
            summaryItems.appendChild(li);
        });

        summaryTotal.textContent = formatMoney(total);
    }

    /* =================================================================
       ВАЛИДАЦИЯ И ОТПРАВКА
       ================================================================= */

    /** Базовая клиентская валидация. Возвращает массив строк-ошибок. */
    function validate() {
        const errors = [];
        const name = document.getElementById('customer_name').value.trim();
        const phone = document.getElementById('customer_phone').value.trim();
        const eventDate = eventDateInput.value;
        const guests = parseInt(guestsInput.value, 10) || 0;
        const occasion = occHidden.value.trim();

        // Повод: при отсутствии — отдельное наглядное предупреждение у блока выбора
        setOccasionWarning(!occasion);
        if (!occasion) errors.push('Выберите повод мероприятия.');

        if (!name) errors.push('Укажите имя.');

        if (phoneDigits(phone).length !== 10) {
            errors.push('Укажите телефон: ровно 10 цифр после +7.');
        }

        if (!eventDate) {
            errors.push('Выберите дату банкета.');
        } else {
            // Дата выбрана — проверяем диапазон: не в прошлом и не далее 2 лет
            if (eventDateInput.min && eventDate < eventDateInput.min) {
                errors.push('Дата банкета не может быть в прошлом.');
            }
            if (eventDateInput.max && eventDate > eventDateInput.max) {
                errors.push('Дату банкета можно выбрать не далее чем на 2 года вперёд.');
            }
        }

        if (guests < 1) errors.push('Количество гостей должно быть больше нуля.');
        return errors;
    }

    /** Показывает сообщение в блоке результата. */
    function showResult(type, messages) {
        resultBox.hidden = false;
        resultBox.className = 'result ' + type;

        if (Array.isArray(messages)) {
            resultBox.innerHTML =
                '<strong>Проверьте данные:</strong><ul>' +
                messages.map(function (m) { return '<li>' + m + '</li>'; }).join('') +
                '</ul>';
        } else {
            resultBox.innerHTML = messages;
        }
        resultBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /** Обработчик отправки формы. */
    async function handleSubmit(event) {
        event.preventDefault();

        const errors = validate();
        if (errors.length > 0) {
            showResult('error', errors);
            return;
        }

        const { menu, extras, guests } = getSelection();
        const payload = {
            customer_name: document.getElementById('customer_name').value.trim(),
            customer_phone: document.getElementById('customer_phone').value.trim(),
            occasion: occHidden.value.trim(),
            event_date: document.getElementById('event_date').value,
            guests_count: guests,
            menu_code: menu ? menu.value : '',
            extra_codes: extras.map(function (e) { return e.value; }),
            comment: document.getElementById('comment').value.trim()
        };

        submitBtn.disabled = true;
        submitBtn.textContent = 'Отправка…';

        try {
            const response = await fetch('/api/applications', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await response.json();

            if (response.ok && data.success) {
                showResult('success',
                    `<strong>${data.message}</strong><br>` +
                    `Статус: «${data.status}». ` +
                    `Итоговая стоимость: <b>${formatMoney(data.total)}</b>.<br>` +
                    `Наш менеджер свяжется с вами в ближайшее время.`);
                // Сброс формы и состояния выбора повода
                form.reset();
                markSelected(null);
                occCustomWrap.classList.remove('open');
                occHidden.value = '';
                setOccasionWarning(false);
                phoneInput.value = '+7 ';
                renderOccasion();
                recalc();
            } else {
                showResult('error', data.errors || ['Не удалось оформить заявку.']);
            }
        } catch (err) {
            showResult('error', 'Ошибка соединения с сервером. Попробуйте позже.');
        } finally {
            submitBtn.disabled = false;
            submitBtn.textContent = 'Оформить заявку';
        }
    }

    /* =================================================================
       ИНИЦИАЛИЗАЦИЯ
       ================================================================= */

    // Дата банкета: минимум — сегодня (нельзя выбрать прошедший день),
    // максимум — ровно 2 года вперёд.
    const now = new Date();
    eventDateInput.min = now.toISOString().split('T')[0];
    const maxDate = new Date(now.getFullYear() + 2, now.getMonth(), now.getDate());
    eventDateInput.max = maxDate.toISOString().split('T')[0];

    // Префикс телефона при загрузке (на случай пустого поля)
    if (!phoneInput.value.trim()) phoneInput.value = '+7 ';

    // Пересчёт сметы на любое изменение в форме
    form.addEventListener('change', recalc);
    form.addEventListener('input', recalc);
    form.addEventListener('submit', handleSubmit);

    // Первичный расчёт и состояние повода при загрузке
    recalc();
    renderOccasion();

    /* =================================================================
       АНИМАЦИИ ПОЯВЛЕНИЯ ПРИ ПРОКРУТКЕ
       Через IntersectionObserver добавляем класс .is-visible элементам
       с классом .reveal, когда они попадают в зону видимости. Это даёт
       плавное «всплывание» секций по мере прокрутки. Если браузер не
       поддерживает наблюдатель — просто показываем всё сразу.
       ================================================================= */
    const revealItems = document.querySelectorAll('.reveal');

    if ('IntersectionObserver' in window && revealItems.length > 0) {
        const observer = new IntersectionObserver(function (entries, obs) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) {
                    entry.target.classList.add('is-visible');
                    obs.unobserve(entry.target);   // анимируем один раз
                }
            });
        }, {
            threshold: 0.12,
            rootMargin: '0px 0px -8% 0px'
        });

        revealItems.forEach(function (item) { observer.observe(item); });
    } else {
        // Фолбэк: показываем элементы без анимации
        revealItems.forEach(function (item) { item.classList.add('is-visible'); });
    }
});
