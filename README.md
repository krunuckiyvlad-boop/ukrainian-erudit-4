# Український Ерудит

Браузерна гра на Python, Flask та Flask-SocketIO. Сервер є авторитетним для стану кімнати, підставок, ходів, словника і підрахунку балів. Інтерфейс: `templates/index.html`, `static/style.css`, `static/script.js`.

## Словник ВЕСУМ — обов’язкова підготовка

Використовується саме офіційний `brown-uk/dict_uk`, pinned на release `v6.8.6`: build-скрипт запускає офіційний `./gradlew expand` і бере `out/words_spell.txt`. Дані не закомічені в Git; не замінюйте їх власним невеликим списком.

Потрібні Git, JDK 11+ та приблизно 5 ГБ вільної RAM (вимога upstream):

```bash
python prepare_dictionary.py
```

Після успішної генерації має бути `dictionary/words_spell.txt`. Перевірте `/health`: `dictionary_ready` має бути `true` і `dictionary_words` — ненульовим. Без словника сервер відмовляє стартувати партію та приймати ходи, а не приймає всі слова.

VESUM data are CC BY-NC-SA 4.0 (non-commercial); attribution and license details are in `dictionary/ATTRIBUTION.md`. Upstream generator code is GPL-3.0-or-later. Це окремі ліцензії. Комерційне використання словникових даних не дозволене без дозволу правовласників.

## Локальний запуск

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate; macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python prepare_dictionary.py
python app.py
```

Відкрийте http://127.0.0.1:5000. Створіть кімнату, поділіться посиланням/кодом, дочекайтеся потрібної кількості учасників і натисніть «Розпочати гру».

## Render

Render застосунок використовує `render.yaml`. Перед деплоєм необхідно забезпечити файл `dictionary/words_spell.txt` у build image. Генерація в Render може не пройти: офіційний VESUM build вимагає близько 5 GiB RAM, а це може перевищувати доступний ліміт плану. Рекомендовано згенерувати словник в окремому середовищі з достатньою пам’яттю й завантажити його як приватний build artifact/підключити persistent disk за умовами ліцензії; не робіть публічний artifact, якщо не готові виконувати CC BY-NC-SA.

1. Завантажте файли цього репозиторію на GitHub.
2. На Render виберіть **New → Blueprint**, під’єднайте цей репозиторій та підтвердіть `render.yaml`.
3. Перед запуском переконайтесь, що `dictionary/words_spell.txt` доступний у сервісі. Health endpoint: `/health`.
4. Один процес/instance — необхідно для поточного in-memory керування кімнатами. Перезапуск процесу очищує кімнати; для production потрібні Redis adapter і сховище стану. Render free services можуть засинати.

## Поточні обмеження

Це не завершений production-реліз. Кімнати зберігаються в пам’яті одного процесу; довготривале відновлення після рестарту й масштабування на кілька інстансів ще не реалізовані. Треба також перевірити вибрану таблицю кількості/вартості фішок проти конкретного фізичного видання правил. Онлайн-таймер серверний; хід завершується автоматичним пропуском після вичерпання часу.
