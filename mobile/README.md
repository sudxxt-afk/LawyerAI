# LawyerAI — мобильное приложение

Кроссплатформенное приложение (iOS + Android, одна кодовая база) на **Expo React Native**
(SDK 58, React 19, TypeScript). Тот же API-клиент и те же дизайн-токены, что у веб-версии.
Контракт: `../API.md`. Проект — **не** Studstartup, без Telegram.

## Выбор стека

Flutter в этой VM не установлен — по заданию выбран **Expo React Native**
(`npx create-expo-app --template blank-typescript`), установка Flutter не потребовалась.
Навигация — **React Navigation** (native-stack + bottom-tabs): задание разрешает
Expo Router или React Navigation, выбран React Navigation как более простой,
без file-based роутинга. Все используемые нативные модули входят в Expo Go.

## Дизайн

- Светлая тема: фон `#FFFFFF` / `#F8F8FC`, текст `#111827`, вторичный `#4B5563`,
  акцент плоский индиго `#4338CA`, границы `#E5E7EB`, радиус 8–12 px.
- Без градиентов. В интерфейсе нет слова «DeepSeek» и нет дисклеймеров.
- Токены: `src/theme.ts`. Макеты v3: `~/workspace/imagine_media/media-generation-lawyerai-mobile-screens-v3-*.webp`.
- Логотип: `assets/logo.webp` (в UI и онбординге); `assets/icon.png` и
  `assets/splash.png` — тот же логотип, конвертированный в настоящий PNG
  (Expo требует PNG для иконки и сплеша).

## Безопасность (аудит, C-03/M-09)

Токен авторизации хранится **только** в `expo-secure-store` (iOS Keychain /
Android Keystore). Запрещён любой fallback токена в AsyncStorage: если
SecureStore недоступен (например, веб-версия Expo Go), вход завершается
понятной ошибкой на экране входа, а не тихой записью токена в незащищённое
хранилище. AsyncStorage используется только для нечувствительных настроек:
флаг онбординга, тема, язык. Проверка: `grep -rn AsyncStorage src/` —
записи токена там нет; `clearToken()` дополнительно удаляет возможный
устаревший токен из AsyncStorage.

## Структура

```
App.tsx                    — провайдеры (Auth, Navigation), сплеш
index.ts                   — точка входа Expo
app.json                   — имя LawyerAI, иконка/сплеш, bundle id ru.lawyerai.app
src/
  api.ts                   — клиент API (зеркало веб-клиента): auth, чаты (+SSE-стриминг
                             через XMLHttpRequest), поиск юриста, шаблоны, документы,
                             проверка договора, настройки, тарифы, оплата, админка
  auth.tsx                 — AuthContext: вход/регистрация/выход, сессия
  storage.ts               — токен (только SecureStore) + нечувствительные настройки
  files.ts                 — скачивание DOCX/PDF и шаринг (expo-file-system legacy + sharing)
  theme.ts                 — дизайн-токены
  navigation.tsx           — корневой стек + нижние вкладки
  components/ui.tsx        — Button, Field, Chip, EmptyState, LoadingView, ErrorView,
                             ProgressBar, Card
  screens/
    OnboardingScreen.tsx   — 3 слайда (два чата, проверенные источники, договоры) + «Пропустить»
    AuthScreen.tsx         — вход/регистрация (email + пароль, тип пользователя)
    ChatsScreen.tsx        — список чатов: табы Юрист/Обычный, поиск, долгое нажатие —
                             закрепить / переименовать / удалить
    ChatScreen.tsx         — чат: потоковый ответ, стоп, повтор, копировать, оценка,
                             фото/файл, источники (режим юриста, шторка снизу)
    ContractsScreen.tsx    — каталог договоров: поиск, категории чипами
                             (GET /api/templates/categories), сортировка
                             (популярные / новые / по названию), GET /api/templates?q=&category=&sort=
    QuestionnaireScreen.tsx — анкета: один вопрос на экран, прогресс-бар, валидация
    ContractPreviewScreen.tsx — предпросмотр текста договора, генерация, скачивание/шаринг
    DocumentsScreen.tsx    — список документов: фильтры (все/корзина), поиск
    DocumentDetailScreen.tsx — детали: скачивание, шаринг, новая версия, дублирование,
                             удаление/восстановление
    ProfileScreen.tsx      — профиль, тариф и лимиты
    SettingsScreen.tsx     — настройки (профиль, чаты, документы, уведомления,
                             безопасность/сессии, данные, внешний вид)
    BillingScreen.tsx      — тарифы, оформление, счета, отмена автопродления
```

## Экраны и навигация

Вкладки: **Чаты / Договоры / Документы / Профиль**.
Стек: онбординг → вход → вкладки → Чат, Анкета, Предпросмотр договора,
Детали документа, Настройки, Оплата.

## Запуск

```bash
cd ~/workspace/lawyerai/mobile
npm install
npx expo start
```

- Откройте в **Expo Go** на телефоне (скан QR) или нажмите `a` (Android-эмулятор),
  `i` (iOS-симулятор, только macOS), `w` (веб-предпросмотр).
- Все нативные модули (SecureStore, Sharing, FileSystem, ImagePicker,
  DocumentPicker, Clipboard) входят в Expo Go — dev build не нужен.

### Переменные окружения

```bash
cp .env.example .env
```

| Переменная | По умолчанию | Зачем |
|---|---|---|
| `EXPO_PUBLIC_API_URL` | `http://localhost:8000` | URL бэкенда FastAPI |

На физическом телефоне `localhost` — это сам телефон. Укажите LAN-адрес
компьютера с запущенным бэкендом, например `EXPO_PUBLIC_API_URL=http://192.168.1.10:8000`,
и убедитесь, что бэкенд слушает `0.0.0.0` и разрешает CORS для Expo Go.

### Бэкенд (для локальной проверки)

```bash
cd ~/workspace/lawyerai/backend
uvicorn app.main:app --reload --port 8000
```

## Проверка

```bash
npx tsc --noEmit   # типовая проверка — проходит
npx expo export    # сборка бандлов Android + iOS — проходит
```

Сборка в стор не требуется. Для production: `npx eas-cli@latest build`
(нужен аккаунт Expo и `eas.json`).

## Каталог договоров

Рассчитан на 30+ шаблонов (цель — 80; исследование: 54 проверенных шаблона,
10 категорий — `~/workspace/lawyerai-research/templates.json`).
Категории берутся с сервера (`GET /api/templates/categories`); запасной список
на случай недоступности — в `ContractsScreen.tsx` (`CATEGORY_LABELS`):
Бизнес, Работа, Частные, Недвижимость, Семья, Наследство, Претензии,
Заявления, Иски, Деньги и займы. Поиск с дебаунсом 400 мс, сортировка
отправляется серверу (`sort=popular|new|name`) и дублируется на клиенте.

## Известные ограничения

- Предпросмотр PDF внутри приложения не встроен (нет PDF-вьюера): в деталях
  документа показан текст, если его вернул сервер, иначе предлагается скачать файл.
- Потоковый ответ чата реализован через `XMLHttpRequest`, так как `fetch`
  в React Native не даёт потокового чтения тела ответа.
- Вложение фото/файла в чат: файл прикрепляется к следующему сообщению
  (отправка вложений отдельным эндпоинтом на сервере не предусмотрена).
- Вход в веб-версии Expo Go недоступен осознанно: SecureStore там не работает,
  а токен в AsyncStorage не пишется (см. «Безопасность» выше).
- Дата в анкете вводится текстом `ДД.ММ.ГГГГ` (нативного date-picker нет).
- `Alert.prompt` не используется: переименование чата — через модальное окно,
  работает и на Android, и на iOS.
