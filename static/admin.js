/* =====================================================================
   АДМИН-ПАНЕЛЬ — управление заявками без перезагрузки страницы.
     1) Смена статуса заявки (select → POST /api/applications/<id>/status).
     2) Удаление заявки (кнопка → DELETE /api/applications/<id>).
     3) Лёгкие анимации (плавное исчезновение удалённой строки, тосты).

   Все запросы идут на сервер через fetch; интерфейс обновляется только
   после успешного ответа, поэтому экран всегда отражает реальное
   состояние базы данных.
   ===================================================================== */

document.addEventListener('DOMContentLoaded', function () {

    const toast = document.getElementById('toast');
    let toastTimer = null;

    /** Показывает всплывающее уведомление (тост) внизу экрана. */
    function showToast(message, type) {
        if (!toast) return;
        toast.textContent = message;
        toast.className = 'toast toast--' + (type || 'ok');
        toast.hidden = false;
        // Перезапуск CSS-анимации появления
        void toast.offsetWidth;
        toast.classList.add('toast--show');

        clearTimeout(toastTimer);
        toastTimer = setTimeout(function () {
            toast.classList.remove('toast--show');
            setTimeout(function () { toast.hidden = true; }, 300);
        }, 2600);
    }

    /* =================================================================
       СМЕНА СТАТУСА
       ================================================================= */
    document.querySelectorAll('.status-select').forEach(function (select) {
        // При загрузке подкрашиваем select в цвет текущего статуса
        applyStatusColor(select);

        select.addEventListener('change', async function () {
            const row = select.closest('tr');
            const appId = row.dataset.appId;
            const newStatus = select.value;
            const prevStatus = select.dataset.status;

            select.disabled = true;
            try {
                const response = await fetch('/api/applications/' + appId + '/status', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ status: newStatus })
                });
                const data = await response.json();

                if (response.ok && data.success) {
                    select.dataset.status = data.status;
                    row.dataset.status = data.status;
                    applyStatusColor(select);
                    flashRow(row);
                    showToast('Заявка №' + appId + ': статус «' + data.status + '»', 'ok');
                } else {
                    select.value = prevStatus;              // откатываем выбор
                    showToast(data.error || 'Не удалось изменить статус.', 'err');
                }
            } catch (err) {
                select.value = prevStatus;
                showToast('Ошибка соединения с сервером.', 'err');
            } finally {
                select.disabled = false;
            }
        });
    });

    /** Красит select в зависимости от статуса (через data-атрибут + CSS). */
    function applyStatusColor(select) {
        select.setAttribute('data-status', select.value);
    }

    /** Короткая подсветка строки после успешного изменения. */
    function flashRow(row) {
        row.classList.remove('row-flash');
        void row.offsetWidth;
        row.classList.add('row-flash');
    }

    /* =================================================================
       УДАЛЕНИЕ ЗАЯВКИ С ОКНОМ ОТМЕНЫ (5 секунд)
       Логика: по клику строка помечается «к удалению» и плавно гаснет,
       внизу появляется панель с обратным отсчётом и кнопкой «Отменить».
       Если за 5 секунд не отменить — заявка реально удаляется на сервере.
       Если нажать «Отменить» — строка восстанавливается, запрос не уходит.
       ================================================================= */
    const UNDO_SECONDS = 5;
    const undoBar = document.getElementById('undo-bar');
    const undoText = document.getElementById('undo-text');
    const undoCount = document.getElementById('undo-count');
    const undoBtn = document.getElementById('undo-btn');
    const undoRing = document.querySelector('.undo-ring__progress');

    // Длина окружности индикатора (r = 15.5) — для анимации обводки
    const RING_LEN = 2 * Math.PI * 15.5;
    if (undoRing) {
        undoRing.style.strokeDasharray = RING_LEN.toFixed(1);
        undoRing.style.strokeDashoffset = '0';
    }

    let activeUndo = null;   // {row, appId, remaining, interval}

    document.querySelectorAll('.js-delete').forEach(function (button) {
        button.addEventListener('click', function () {
            const row = button.closest('tr');
            const appId = row.dataset.appId;
            startUndoableDelete(row, appId);
        });
    });

    if (undoBtn) {
        undoBtn.addEventListener('click', function () {
            if (activeUndo) cancelDelete(activeUndo);
        });
    }

    /** Запускает удаление с отсчётом. Если уже есть «висящее» — фиксирует его сразу. */
    function startUndoableDelete(row, appId) {
        if (activeUndo) commitDelete(activeUndo);   // не копим несколько отсчётов

        // Помечаем строку и блокируем её элементы управления
        row.classList.add('row-pending');
        row.querySelectorAll('button, select').forEach(function (el) { el.disabled = true; });

        const undo = { row: row, appId: appId, remaining: UNDO_SECONDS, interval: null };
        activeUndo = undo;
        showUndoBar(undo);

        undo.interval = setInterval(function () {
            undo.remaining -= 1;
            if (undo.remaining <= 0) {
                commitDelete(undo);          // время вышло — удаляем
            } else {
                updateUndoBar(undo);
            }
        }, 1000);
    }

    /** Реально удаляет заявку на сервере и убирает строку из таблицы. */
    async function commitDelete(undo) {
        clearInterval(undo.interval);
        if (activeUndo === undo) activeUndo = null;
        hideUndoBar();

        const row = undo.row;
        const appId = undo.appId;
        try {
            const response = await fetch('/api/applications/' + appId, { method: 'DELETE' });
            const data = await response.json();

            if (response.ok && data.success) {
                row.classList.add('row-removing');
                setTimeout(function () { row.remove(); checkEmpty(); }, 420);
                showToast('Заявка №' + appId + ' удалена.', 'ok');
            } else {
                restoreRow(row);
                showToast(data.error || 'Не удалось удалить заявку.', 'err');
            }
        } catch (err) {
            restoreRow(row);
            showToast('Ошибка соединения с сервером.', 'err');
        }
    }

    /** Отмена удаления: возвращаем строку в исходное состояние. */
    function cancelDelete(undo) {
        clearInterval(undo.interval);
        if (activeUndo === undo) activeUndo = null;
        hideUndoBar();
        restoreRow(undo.row);
        showToast('Удаление заявки №' + undo.appId + ' отменено.', 'ok');
    }

    /** Снимает пометку «к удалению» и разблокирует элементы строки. */
    function restoreRow(row) {
        row.classList.remove('row-pending');
        row.querySelectorAll('button, select').forEach(function (el) { el.disabled = false; });
    }

    /* --- Управление панелью отмены --- */
    function showUndoBar(undo) {
        updateUndoBar(undo);
        undoBar.hidden = false;
        void undoBar.offsetWidth;                 // перезапуск анимации появления
        undoBar.classList.add('undo-bar--show');
    }

    function updateUndoBar(undo) {
        undoText.textContent = 'Заявка №' + undo.appId + ' будет удалена';
        undoCount.textContent = undo.remaining;
        // Прогресс кольца: чем меньше осталось — тем сильнее «съедается» обводка
        if (undoRing) {
            const fraction = undo.remaining / UNDO_SECONDS;
            undoRing.style.strokeDashoffset = (RING_LEN * (1 - fraction)).toFixed(1);
        }
    }

    function hideUndoBar() {
        undoBar.classList.remove('undo-bar--show');
        setTimeout(function () { undoBar.hidden = true; }, 300);
    }

    /** Если после удаления заявок не осталось — показываем заглушку. */
    function checkEmpty() {
        const rows = document.querySelectorAll('.admin-table tbody tr');
        if (rows.length === 0) {
            const table = document.querySelector('.admin-table');
            if (table) {
                const msg = document.createElement('p');
                msg.className = 'empty';
                msg.innerHTML = 'Заявок пока нет. Оформите первую на <a href="/">главной странице</a>.';
                table.replaceWith(msg);
            }
        }
    }
});
