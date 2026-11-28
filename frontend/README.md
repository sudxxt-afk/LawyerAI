# LawyerAI — Frontend (React + Vite + TypeScript)

## Запуск

```bash
cd ~/workspace/lawyerai/frontend
npm install
npm run dev      # http://localhost:5173, прокси /api -> http://localhost:8000
npm run build    # tsc + vite build -> dist/
```

Backend запускается отдельно (`backend/`): `uvicorn app.main:app --reload --port 8000`.
Пока backend не запущен, интерфейс показывает понятное предупреждение
«Backend не запущен на порту 8000» и работает на встроенных данных:
каталог шаблонов (54 проверенных шаблона из `~/workspace/lawyerai-research/templates.json`,
10 категорий), тарифы, демо-пример ответа на лендинге (помечен «демо»).
Фальшивые чаты/документы как настоящие не показываются.

## Маршруты

| Маршрут | Экран |
|---|---|
| `/` | Лендинг: режимы чата, проверенные источники, шаблоны, как это работает, тарифы, FAQ |
| `/login`, `/register`, `/forgot` | Вход, регистрация (тип пользователя: частное лицо / ИП / компания / юрист), сброс пароля |
| `/app` | Дашборд: недавние чаты и документы, быстрые действия, тариф |
| `/app/lawyer` | Чат с юристом: список чатов, панель источников, глубина/область/регион, стриминг, стоп/повтор, копирование, оценка |
| `/app/chat` | Обычный чат (без панели источников и юридических настроек) |
| `/app/contracts` | Каталог договоров: поиск, категории чипами, сортировка (популярные / новые / по названию) |
| `/app/contracts/category/:category` | Страница категории шаблонов |
| `/app/contracts/:slug` | Конструктор: шаги анкеты, живой A4-предпросмотр, валидация, скачивание DOCX/PDF |
| `/app/review` | Проверка договора: загрузка DOCX/PDF, риски с уровнями и нормами, отчёт PDF |
| `/app/documents` | Мои документы: таблица, DOCX/PDF, дублирование, переименование, удаление/восстановление, избранное ★ |
| `/app/library` | Библиотека: избранное, сохранённые нормы, папки |
| `/pricing`, `/app/billing` | Тарифы; текущий тариф, лимиты, история платежей, смена тарифа, автопродление |
| `/app/settings/:tab` | Профиль, Чаты, Документы, Уведомления, Безопасность, Данные, Внешний вид (только светлая тема, размер шрифта) |
| `/admin/:section` | Статистика, пользователи, очередь качества, промпты, модели, источники, шаблоны, тарифы (только для админов) |
| `/privacy`, `/terms`, `/offer`, `*` | Правовые страницы, 404 |

## API

Клиент — `src/api.ts`, JWT в `localStorage` (`lawyerai_token`), стриминг чата —
fetch + ReadableStream (SSE). Каталог: `GET /api/templates?q=&category=&sort=`,
`GET /api/templates/categories`. Все эндпоинты — по `../API.md`.

## Дизайн

Токены в `src/theme.css`: фон `#FFFFFF` / `#F8F8FC`, текст `#111827`,
вторичный `#4B5563`, акцент плоский индиго `#4338CA`, границы `#E5E7EB`,
радиус 8–12px. Градиентов нет, слова «DeepSeek» нет, текста-дисклеймера нет.
Логотип: `public/logo.webp` (копия из `../assets/logo.webp`).

## Структура

- `src/api.ts` — API-клиент и типы
- `src/auth.tsx` — AuthProvider / useAuth
- `src/data.ts` — тарифы, источники, FAQ, демо-ответ
- `src/researchTemplates.ts` — 169 шаблонов из исследования (сгенерировано, см. `scripts/generate_research_templates.py`)
- `src/components/ui.tsx` — Header, Footer, Sidebar, Modal, Toast
- `src/components/chat.tsx` — ChatMessage, SourcesPanel, ContractPreview (A4)
- `src/pages/` — страницы по маршрутам
