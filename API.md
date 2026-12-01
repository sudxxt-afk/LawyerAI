# LawyerAI — shared API contract (READ THIS FIRST, all builders)

Workdir: `~/workspace/lawyerai/`. Repo: `sudxxt-afk/LawyerAI`, branch `main`.
Locked design: light bg #FFFFFF / #F8F8FC, text #111827, secondary #4B5563, accent FLAT indigo
#4338CA (dark #312E81, light bg #EEF0FF), borders #E5E7EB, radius 8-12px, NO gradients anywhere,
NO word "DeepSeek" anywhere in UI. Logo: `assets/logo.webp` (letter L, column + check).
NO disclaimer / "not legal advice" text anywhere — user removed it.
Platforms: website + cross-platform mobile app. NO Telegram. NOT Studstartup.

## Backend (Python + FastAPI, `backend/`)
- Run: `uvicorn app.main:app --reload --port 8000`. Env: `OPENROUTER_API_KEY` (optional —
  missing = MOCK mode, log "mock mode, no OPENROUTER_API_KEY", return realistic answers),
  `OPENROUTER_API_BASE=https://openrouter.ai/api/v1`, `OPENROUTER_MODEL` (default
  `deepseek/deepseek-chat-v3.1`), `OPENROUTER_LAWYER_MODEL` (default same, stronger),
  `OPENROUTER_CHEAP_MODEL` (default `deepseek/deepseek-v4.1-flash`), `DATABASE_URL`
  (default `sqlite:///./lawyerai.db` — когда переменная вообще не задана;
  shipped `backend/.env.example` задаёт `sqlite:///./data/lawyerai.db`, файл
  в compose-volume `lawyerai_data`, см. docker-compose.yml), `JWT_SECRET` (ОБЯЗАТЕЛЕН, dev default НЕТ:
  `config._required_secret` бросает `RuntimeError` при старте, если не задан
  или короче 32 символов), `CORS_ORIGINS`.
- OpenRouter client: `backend/app/llm.py` — OpenAI-compatible POST /chat/completions,
  streaming SSE passthrough; if no key, mock generator returns structured legal answer
  built from local RAG citations. Never hardcode a key.
- Auth: JWT (python-jose), пароли argon2id (argon2-cffi); старые bcrypt-хэши `$2b$` проверяются и мигрируются при входе. `POST /api/auth/register`,
  `POST /api/auth/login`, `POST /api/auth/refresh`, `GET /api/auth/me`,
  `POST /api/auth/forgot`, `POST /api/auth/reset`, `GET /api/auth/sessions`,
  `DELETE /api/auth/sessions/{id}`. All other /api/* require Bearer except /health, /api/tariffs.
  Web has a real password-change flow (`POST /api/auth/change-password` from
  Settings) and a `/reset` page wired to `POST /api/auth/reset`. Email change
  is explicitly unsupported by the backend (no endpoint) — do not re-implement it.
- Metrics (IDEAS.md #12): `GET /api/metrics` — текст Prometheus 0.0.4, только для
  админа (без токена 401, обычный пользователь 403; доступен и в maintenance mode).
  Счётчики из middleware на каждый запрос (метод, шаблон пути, статус, latency
  p50/p95, 5xx, uptime); стоимость модели — из реальных `UsageCounter` в БД
  (`lawyerai_model_cost_usd_total`, `lawyerai_model_cost_usd_average_per_call`).
  Без новых зависимостей (stdlib). Prometheus: `scrape_configs: [{job_name:
  lawyerai, bearer_token: <admin JWT>, static_configs: [{targets: [host:8000]}]}]`
  (токен администратора протухает — для постоянного скрейпа обновляйте его).
- Госпошлина (IDEAS.md #14): публичные эндпоинты без auth и тарифа,
  `GET /api/gosposhlina` (6 видов расчёта: ключ, название, статья,
  нужна ли цена иска, плательщики) и `POST /api/gosposhlina/calculate`
  `{kind, amount?, payer?}` → `{kind, title, article, amount, fee,
  breakdown:[{label, value}], max_fee?, note}`. Шкалы имущественных
  исков — ст. 333.19 п. 1 пп. 1 (СОЮ, максимум 900 000 ₽) и ст. 333.21
  п. 1 пп. 1 (арбитраж, максимум 10 000 000 ₽) в ред. ФЗ № 259-ФЗ
  от 08.08.2024 (с 09.09.2024); фиксированные: неимущественный иск
  3 000/20 000 ₽ (пп. 3), развод 5 000 ₽ с каждого супруга (пп. 5),
  апелляция 3 000/15 000 ₽ (пп. 19), кассация 5 000/20 000 ₽ (пп. 20).
  Деньги — целые рубли (int, без float), округление до полных рублей
  по п. 6 ст. 52 НК РФ. Неизвестный вид, отсутствующая/нулевая цена
  иска там, где нужна, неверный плательщик → 422. Мобильного экрана
  нет — API готов для будущего экрана. Реализация: `backend/app/gosposhlina.py`
  + `backend/app/routers/gosposhlina.py`, страница `/app/gosposhlina`.
- Chats: `GET/POST /api/chats?mode=general|lawyer&case_id=…`, `GET/PATCH/DELETE /api/chats/{id}`,
  `GET /api/chats/{id}/export-pdf` (whole consultation as PDF, owner only — IDEA #18),
  `POST /api/chats/{id}/pin`, `POST /api/chats/{id}/messages` (SSE stream),
  `GET /api/chats/{id}/messages?limit=20&before_id=…`, `POST /api/chats/{id}/messages/{mid}/rate`,
  `POST /api/chats/{id}/messages/{mid}/retry`,
  `GET /api/chats/{id}/messages/{mid}/stream?offset=0` (SSE resume). Chat object
  carries `case_id` (null = no case, IDEAS.md #30); `POST /api/chats` accepts
  an optional `case_id` to create the chat inside a case. Message object:
  `{id, role, content, sources:[{act,article,part,edition_date,url,title}], model, tokens, rating, suggestions:[...], created_at}`.
  Prompt-injection guard (IDEAS.md #29): a message that tries to override
  the system prompt (ignore/forget instructions, reveal the system prompt,
  developer/DAN mode, drop the filters) is rejected with 422 and a plain
  message, is never persisted and does not consume the daily request quota;
  only the message text is scanned, never attachment content.
  Lawyer-mode messages also carry `retrieval: {mode: "hybrid"|"hybrid_no_rerank"|"tfidf"|"unavailable",
  degraded: bool, embeddings: bool, reranker: bool, hyde: bool}` (on the POST JSON and on the SSE
  `done` event); UI should show a degraded indicator when `degraded` is true.
  History pagination (IDEAS.md #10): `GET /chats/{id}/messages` returns
  `{messages:[…], has_more, next_before_id}` — first page is the `limit`
  latest messages in chronological order; `limit` defaults to 20 and is
  clamped to [1, 100] (never 422); pass `next_before_id` as `before_id`
  for the next (older) page. `before_id` of a message outside this chat
  is 404; a foreign chat is 404. SSE: every event carries a sequential
  `id:` (0-based, per stream); `…/stream?offset=N` re-streams a saved
  assistant message from N CHARACTERS into its content (same word `delta`
  chunks + `done` with the full message); `offset >= len(content)` yields
  only `done`; a non-assistant message or a foreign chat is 404,
  negative `offset` is 422.
  Rate endpoint: `reason: null` clears the reason (200); `rating: null` clears the rating;
  `rating: "1"` now coerces to 1.
- Lawyer answer structure (7 parts, in Russian): 1 short conclusion, 2 what the law says
  (with act/article/part/edition), 3 what courts say, 4 what to do (steps), 5 risks,
  6 sources (clickable list), 7 next step (buttons: build document / check contract).
  Max 2 clarifying questions. Post-check: every cited article must exist in the
  knowledge base — invented numbers are stripped and regeneration is attempted once.
  Structure post-check (IDEAS.md #26): the answer must keep all 7 section headers;
  in real mode a missing section triggers one repair regeneration (mock answers
  are always structured).
- Search: `POST /api/lawyer/search {query, region?, depth?}` returns
  `{results:[{title, act, article, snippet, url, source, date, priority,
  needs_primary_verification}], whitelist, provider: "real", p3}` from local RAG first,
  then REAL whitelist web search: the provider resolves an (act, article) pair named
  in the query to its canonical official text (pravo.gov.ru first, ConsultantPlus open
  section as fallback, schedule-gated) and extracts the article body. No paid key.
  Mock provider exists only for tests (`get_provider("mock")`).
  `POST /api/lawyer/search` counts against the lawyer daily limit (atomic
  check-and-bump) and downgrades deep → quick on tariffs without
  `deep_search` (same gate as lawyer chat); response includes `depth` +
  `deep_blocked_reason`.
  Whitelist (24 domains, single source of truth in `backend/app/search.py`):
  pravo.gov.ru, publication.pravo.gov.ru, minjust.gov.ru, rg.ru, kremlin.ru,
  government.ru, duma.gov.ru, council.gov.ru, vsrf.ru, ksrf.ru, sudact.ru, sudrf.ru,
  kad.arbitr.ru, ras.arbitr.ru, nalog.gov.ru, rostrud.gov.ru, cbr.ru, rospotrebnadzor.ru,
  fssp.gov.ru, mintrud.gov.ru, minfin.gov.ru, consultant.ru, base.garant.ru, garant.ru.
  Blacklist: forums, blogs, news retellings, aggregators, судебныерешения.рф.
  Court acts from sudact.ru must be verified against the primary source.
- Knowledge: `backend/data/knowledge/*.json`, each chunk
  `{id, act, article, part, edition_date, text, source_url, tags}`. Search = hybrid
  RAG over chunks (SQLite FTS5 candidates + TF-IDF ranking + local ONNX
  embeddings + reranker, morphology via pymorphy3; pure TF-IDF fallback
  if FTS5 is unavailable, kill-switch `LAWYERAI_DISABLE_FTS5=1`). Seed real texts: ГК ст. 309, 310, 421, 450.1, 782;
  ТК ст. 80, 81, 178; ЗоЗПП ст. 17, 25, 28, 32; ГПК ст. 29; КоАП ст. 5.27; НК/ЖК excerpts.
- Contracts: `GET /api/templates` (500 templates), `GET /api/templates/{slug}`,
  `POST /api/documents` {template_slug, answers, case_id?}, `GET /api/documents?case_id=…`,
  `GET /api/documents/{id}`, `PATCH /api/documents/{id}` (new version),
  `GET /api/documents/{id}/download?format=docx|pdf`, `DELETE /api/documents/{id}` (trash),
  `POST /api/documents/{id}/restore`, `POST /api/documents/{id}/duplicate`.

  Document object carries `case_id` (null = no case, IDEAS.md #30).
`GET /api/documents/search?q=&status=active|trash&limit=50` (idea #31):
  full-text search over the user's own documents — title, template title
  and the filled answers of the current version (counterparty, amount,
  address...). AND semantics, case-insensitive, no stemming; each hit
  carries up to 3 `matches: [{field, snippet}]` (±40 chars around the
  hit). Short/empty query, bad status or limit out of 1..100 → 422;
  other users' documents are never returned; no token → 401.

  PATCH title-only contract: sending only `{"title": "..."}` renames the
  document without minting a new version, regenerating files, or consuming
  the docs limit. PATCH with answers keeps the old behavior (validate, new
  version, regenerate, limit check). PATCH with neither title nor answers → 400.
  Templates in `backend/templates/*.json`: `{slug, title, category, version, fields:[{key,label,type,required,placeholder,hint,validation}], clauses:[{id,title,text,condition?}], variables}`.
  DOCX via python-docx, PDF via reportlab.
- Cases (folders, IDEAS.md #30): `GET/POST /api/cases` (create: `{title?, color?}` —
  empty title becomes «Новое дело», `color` is `""` or a `#RRGGBB` hex code, else 422),
  `GET/PATCH/DELETE /api/cases/{id}`, `POST /api/cases/{id}/chats/{chat_id}` and
  `DELETE /api/cases/{id}/chats/{chat_id}` (bind/unbind a chat),
  `POST /api/cases/{id}/documents/{doc_id}` and `DELETE /api/cases/{id}/documents/{doc_id}`
  (bind/unbind a document). `GET /api/cases/{id}/export-pdf` (IDEAS.md #34):
  the whole case as one PDF — every consultation in the case (chronological,
  with sources) plus the list of its documents; owner only (foreign case 404),
  filename `case_<id>_<YYYYMMDD>.pdf`. Case object: `{id, title, color, chats_count, documents_count,
  created_at, updated_at}`. Deleting a case only unbinds its chats and documents
  (`case_id` → null) — nothing inside is deleted. Lists filter by case:
  `GET /api/chats?case_id=…`, `GET /api/documents?case_id=…`. Owner-only throughout:
  a foreign case or object is 404. All case mutations are audit-logged
  (`case.create/update/delete/bind_chat/unbind_chat/bind_document/unbind_document`).
  Russian sum-in-words: `backend/app/num2words_ru.py` with tests.
- Review: `POST /api/review/upload` (docx/pdf/txt upload → text extract;
  Upload writes nothing to `backend/uploads/` anymore (parsed from memory); DOCX decompression
  bounded (50 MB / 1000 entries); PDF page limit 200 enforced before parsing.
  When ClamAV is enabled (IDEAS.md #32, `CLAMAV_ENABLED=true`), the upload is scanned
  by clamd before parsing: infected → 422 with the signature name, dead daemon → 503
  (fail-closed); the same gate covers chat attachments
  (`POST /api/chats/{id}/attachments`). Disabled by default — no daemon needed.
  optional form field `template_slug` — reference template for clause-diff,
  see below), `GET /api/review/{id}` returns
  `{score, risks:[{clause, risk, level, norm:{act,article}, suggestion}],
  clause_diff:{template:{slug,title,url}|null, matched_by:"explicit"|"auto"|null,
  confidence, explicit_slug_unknown, no_template_found, clauses_checked,
  clauses_present, missing:[{clause_id, title, template_slug,
  template_url}]}}`.
  Clause-diff (idea 11): compares the upload against a reference template
  and lists its clauses missing from the text. Matching is tolerant to
  wording: normalisation (case, punctuation, ё/е), 4-letter prefix match
  for Russian inflection, and a short synonym map (залог/депозит for
  обеспечительный платёж, наём for аренда, штраф/пеня for неустойка);
  a clause counts as present at >= 50% matched keyword weight
  (`backend/app/clause_diff.py`, tuned: no-deposit contract scores 0.38
  on the deposit clause, paraphrases 0.79–0.92, present clauses 0.67–1.00).
  Template resolution: explicit `template_slug`, else auto-detect
  (cheap title-overlap stage over the catalogue, full clause scoring
  only for the top 5 candidates). Unknown `template_slug` falls back to
  auto-detection (never a 400) with `explicit_slug_unknown: true`; when
  no template matches confidently the report says so
  (`no_template_found: true`, `template: null`) instead of an empty list.
  The section is stored in `reviews.clause_diff_json` (same style as
  `risks_json`); `app/db.py:ensure_schema()` adds the column to
  pre-existing databases, and GET recomputes it from the stored text for
  reviews created before clause-diff. `template_url` is the frontend
  route `/app/contracts/{slug}`. Verify: upload a rental contract
  without a deposit clause with `template_slug=rent-nonresidential` —
  `clause_diff.missing` must contain `deposit` («Обеспечительный
  платёж»); the same contract with the deposit clause paraphrased must
  return an empty `missing` list. Tests:
  `backend/tests/test_clause_diff.py`.
  `GET /api/review/{id}/report` is consumed via authenticated fetch with
  refresh (not `window.open`).
- Deadlines calculator (идея #13, `backend/app/deadlines.py`, stdlib only, no DB):
  публичные эндпоинты без авторизации и тарифа, как каталог шаблонов.
  `GET /api/deadlines` — 10 видов сроков: `{id, title, article, unit, value,
  description, note}`. `POST /api/deadlines/calculate` `{kind, event_date:
  "YYYY-MM-DD"}` → `{kind, title, article, event_date, raw_deadline,
  deadline, shifted, shift_reason, note}`. Правила: месяцы/годы прибавляются
  календарно с усечением до последнего дня месяца (31.01 + 1 мес. = 28.02);
  сроки в днях считаются со дня, следующего за датой события; если последний
  день выпадает на выходной или официальный нерабочий праздничный день —
  перенос на следующий рабочий день (ГПК РФ ст. 108; ГК РФ ст. 193).
  Праздники 2026–2027 в `HOLIDAYS_BY_YEAR` (ст. 112 ТК РФ: 1–8 янв, 23 фев,
  8 мар, 1 мая, 9 мая, 12 июн, 4 ноя) — при наступлении нового года сверить
  с производственным календарём. Неизвестный вид срока или плохая дата → 422.
  Виды: appeal-civil (ГПК 321, 1 мес.), appeal-arbitration (АПК 259, 1 мес.),
  cassation-civil (ГПК 376.1, 3 мес.), cassation-arbitration (АПК 276, 2 мес.),
  appeal-admin-offence (КоАП 30.3, 10 сут.), appeal-criminal (УПК 389.4,
  10 сут.), appeal-administrative (КАС 295, 1 мес.), complaint-bailiff
  (229-ФЗ 122, 10 дн.), consumer-return (ЗоЗПП 25, 14 дн., день покупки
  не считается), limitation-general (ГК 196, 3 года).
  Фронтенд: страница `/app/deadlines` (`frontend/src/pages/Deadlines.tsx`).
  Мобильный экран пока отсутствует — API готов для будущего экрана.
- Interest-395 calculator (идея #15, `backend/app/interest395.py`, stdlib only, no DB):
  публичные эндпоинты без авторизации и тарифа, как каталог шаблонов.
  `GET /api/interest-395` — статья, формула, текущая ставка и вся история
  ключевой ставки ЦБ с 01.08.2016 (54 записи, сверены с cbr.ru 2026-11-29).
  `POST /api/interest-395/calculate` `{amount, start_date, end_date}` →
  `{amount, start_date, end_date, days, segments:[{from, to, days, rate,
  days_in_year, interest}], total_interest, total_due, note}`.
  Правила: start_date — первый день просрочки, end_date (день оплаты)
  включается в расчёт (п. 48 Пленума ВС РФ № 7 от 24.03.2016); проценты =
  долг × ставка × дни / 365 (366 в високосном году); период разбивается
  по датам изменения ставки и по границе года; каждый отрезок округлён
  до копейки (полкопейки — вверх). Периоды до 01.08.2016 не считаются
  (тогда действовали средние ставки по вкладам, п. 39 Пленума № 7).
  Неверная сумма, end_date раньше start_date, start_date до 01.08.2016
  или плохой формат даты → 422. Мобильного экрана нет — API готов для
  будущего экрана. Фронтенд: страница `/app/interest-395`
  (`frontend/src/pages/Interest395.tsx`).
  NaN/Infinity/amount > 10^12 → 422 with a plain message; max amount 1 000 000 000 000 ₽.
- ZPP penalty calculator (идея #16, `backend/app/zpp_penalty.py`, stdlib only, no DB):
  публичные эндпоинты без авторизации и тарифа, как каталог шаблонов.
  `GET /api/zpp-penalty` — статья (Закон РФ № 2300-1, ст. 23, 23.1),
  поправка ФЗ № 500-ФЗ от 28.12.2025 (ст. 3 — с 01.02.2026), режимы,
  формула и потолок. `POST /api/zpp-penalty/calculate`
  `{mode, amount, paid?, start_date, end_date}` →
  `{mode, amount, paid, start_date, end_date, days, rate, raw_penalty,
  cap, cap_applied, total_penalty, total_with_refund, note}`.
  Режимы: `article23` — 1% цены товара за каждый день просрочки
  (ст. 23); `article23-1` — 0,5% предоплаты за каждый день просрочки
  передачи предварительно оплаченного товара (ст. 23.1). День начала
  и день исполнения включаются в расчёт. Потолок: ст. 23 — уплаченная
  сумма, только для периодов, затрагивающих 01.02.2026 и позже
  (переходное правило ФЗ № 500-ФЗ); ст. 23.1 — сумма предоплаты,
  всегда. Деньги — Decimal с копейками, без float; округление до
  копейки (полкопейки — вверх). Неверная сумма, end_date раньше
  start_date, неизвестный режим или плохой формат даты → 422.
  Мобильного экрана нет — API готов для будущего экрана. Фронтенд:
  страница `/app/zpp-penalty` (`frontend/src/pages/ZppPenalty.tsx`).
- Indexation calculator (идея #17, `backend/app/indexation208.py`, stdlib only, no DB):
  публичные эндпоинты без авторизации и тарифа, как каталог шаблонов.
  `GET /api/indexation-208` — статья (ГПК РФ, ст. 208, в ред.
  ФЗ № 98-ФЗ от 16.04.2022, с изм. ФЗ № 255-ФЗ от 08.08.2024 и
  ФЗ № 54-ФЗ от 01.04.2025), метод и источники (КС РФ № 35-П
  от 22.07.2021, Обзор практики ВС РФ от 18.12.2024).
  `POST /api/indexation-208/calculate`
  `{amount, decision_date, execution_date, months: [{month: "YYYY-MM", cpi}]}` →
  `{amount, decision_date, execution_date, days,
  months: [{month, cpi, days, days_in_month, multiplier, running_total}],
  coefficient, indexed_amount, indexation, note}`.
  Период — со дня вынесения решения до дня поступления денег
  взыскателю включительно; множитель месяца =
  1 + (ИПЦ/100 − 1) × дни/дней_в_месяце (неполный месяц —
  пропорционально дням, п. 18 Обзора ВС РФ); месячные индексы
  перемножаются; дефляция (ИПЦ < 100) учитывается и уменьшает
  сумму (п. 24). Месяцы — ровно календарные месяцы периода,
  каждый один раз и по порядку. Деньги — Decimal с копейками,
  без float; округление до копейки (полкопейки — вверх).
  Неверная сумма, неверный ИПЦ (0 или > 200), execution_date
  раньше decision_date, пропуск/дубликат/лишний месяц или плохой
  формат даты → 422. Мобильного экрана нет — API готов для
  будущего экрана. Фронтенд: страница `/app/indexation-208`
  (`frontend/src/pages/Indexation208.tsx`).
- Limitation period calculator (идея #19, `backend/app/limitation.py`, stdlib only, no DB):
  публичные эндпоинты без авторизации и тарифа, как каталог шаблонов.
  `GET /api/limitation-period` — статья (ГК РФ, ст. 196, 200, 202–204, 208),
  Пленум ВС РФ № 43 от 29.09.2015, типы событий, виды приостановок
  (ст. 202) и исключения ст. 208. `POST /api/limitation-period/calculate`
  `{start_date, violation_date?, events: [{type, date?, kind?, start?, end?, description?}]}` →
  `{start_date, effective_start, violation_date, base_deadline, raw_deadline, deadline,
  shifted, shift_reason, cap_date, cap_applied, cap_exempt, days_left, expired, as_of,
  steps, note}`. Типы событий: `interruption` — перерыв (ст. 203, признание
  долга; перезапускает 3-летний срок, только в пределах срока, п. 21 ПП № 43),
  `suspension` — приостановка (ст. 202; виды: force_majeure, war, moratorium,
  law_suspended, mediation), `court` — обращение в суд (ст. 204, включая судебный
  приказ). Пауза сдвигает дедлайн на длину интервала; остаток после конца паузы
  меньше 6 месяцев удлиняется до 6 месяцев от конца паузы (ст. 202 п. 4 / ст. 204
  п. 3). Пересекающиеся паузы сливаются. База — start_date + 3 года календарно
  (29.02 → 28.02); последний день на нерабочий день переносится на следующий
  рабочий день (ст. 193 ГК РФ, производственный календарь + выходные). Предел —
  violation_date + 10 лет (ст. 196 п. 2), применяется после переноса и сам не
  переносится; не применяется, если перерыв или обращение в суд произошли до
  его истечения (п. 8 ПП № 43). Нарушение после даты начала, перерыв до начала,
  конец интервала раньше начала, неизвестный тип/вид, больше 50 событий или
  плохой формат даты → 422. Мобильного экрана нет — API готов для будущего
  экрана. Фронтенд: страница `/app/limitation-period`
  (`frontend/src/pages/LimitationPeriod.tsx`).
- Library/settings/billing/admin:
  `GET/PUT /api/settings` (profile, chats, documents, notifications, security, data, appearance),
  `GET/PUT /api/settings/admin` (admin only: models, search whitelist, prompts, tariffs),
  Settings PUT now deep-merges and returns the same shape as GET; non-dict section → 422.
  `GET /api/prompts`, `POST /api/prompts` (versioned), `GET /api/tariffs`,
  `POST /api/billing/subscribe` (mock provider), `GET /api/billing/invoices`,
  `POST /api/billing/cancel-autorenew`, `GET /api/admin/stats`, `GET /api/admin/users`,
  `GET /api/admin/quality`, `GET /api/admin/audit`, `POST /api/export` (user data archive),
  `POST /api/admin/backups` (admin only: encrypted DB snapshot, body `{passphrase}` 12–512 chars),
  `GET /api/admin/backups`, `GET /api/admin/backups/{id}/download`,
  `POST /api/admin/backups/{id}/restore` (SQLite only; Postgres → 501, restore via psql),
  `DELETE /api/admin/backups/{id}`. Backups: `LAWBK1` + salt + Fernet token
  (PBKDF2-HMAC-SHA256, 390k iterations); passphrase never stored; files in
  BACKUP_DIR (default `backend/data/backups`, inside the Docker volume).
  Restore replaces the whole DB with the snapshot — the backups table
  itself reverts to the snapshot state. See IDEAS.md #27.
  `DELETE /api/account`. `DELETE /api/account` and 2FA setup require step-up
  proof (current password or a valid TOTP code in the request body).
- Tariffs: free (10 lawyer req/day, 3 general/day? define: free 10 lawyer + 20 general /day,
  1 doc/month, 5MB files), standard (unlimited-ish: 200 lawyer/day, 30 docs/mo),
  pro (1000/day, unlimited docs, review), team (per seat). Enforce in middleware, return
  402 with upgrade hint when exhausted. Counters in `usage_counters` table.
- DB: SQLAlchemy, SQLite default, Postgres via DATABASE_URL. Tables per plan §14.
  `backend/app/models.py`, `backend/app/db.py`, `backend/app/seed.py` (admin user
  admin@lawyerai.ru — password ONLY from ADMIN_PASSWORD env, min 16 chars,
  required in production; demo user in dev only; seed KB + templates).
- Tests: `backend/tests/` pytest — sum-in-words, INN/date validation, template render,
  DOCX/PDF non-empty + openable, RAG "увольнение ст 81" → ТК ст.81, "возврат товара 14 дней"
  → ЗоЗПП ст.25, post-check blocks invented article, auth + limits, OpenRouter mock mode.
  Tests must pass: `cd backend && python -m pytest -q`.

## Frontend web (React + Vite + TypeScript, `frontend/`)
- `npm run dev` (5173, proxy /api → localhost:8000), `npm run build` must pass.
- Routes: `/` landing, `/login`, `/register`, `/app` dashboard, `/app/lawyer`,
  `/app/chat`, `/app/contracts`, `/app/contracts/:slug`, `/app/review`,
  `/app/documents`, `/app/library`, `/pricing`, `/app/billing`, `/app/settings/*`,
  `/admin/*`, `/privacy`, `/terms`, `/offer`, `*` 404.
- Design tokens in `src/theme.css` (colors above). Logo from `public/logo.webp`
  (copy from ../../assets/logo.webp). Chat UI: sources panel right (lawyer mode),
  streaming, stop/retry, copy, rating, follow-up suggestion chips (#33).
- API client `src/api.ts` hitting same endpoints above; auth via HttpOnly Secure
  SameSite=Lax cookie set by the backend (not localStorage). `COOKIE_SECURE`
  defaults to `true` when `ENV=prod`.

## Mobile (Expo React Native, `mobile/`) — Flutter toolchain is NOT installed in this VM,
so Expo React Native is the documented choice (one codebase, same API client, same tokens).
- `npx expo start`, tabs: Чаты / Договоры / Документы / Профиль. Onboarding, login,
  both chats, contract catalog + one-question-per-screen questionnaire, document
  preview/download/share, settings. `src/api.ts` mirrors web client.
- If you can install Flutter quickly and prove `flutter doctor` passes, Flutter is
  acceptable instead — but do NOT burn more than 30 min on toolchain; Expo is the default.

## Shared rules for all builders
- No gradients, no "DeepSeek" string in any UI file, no disclaimer text.
- Russian UI. All user-facing strings in Russian.
- Do NOT edit files outside your assigned area (backend / frontend / mobile),
  except shared `API.md` (read-only) and `README.md` (append your section only).
- Write real working code, not stubs. If something must be a stub, mark it
  `STUB:` in code + README and explain why.
- Run your own build/tests before finishing and report exact results.
