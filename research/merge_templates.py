# -*- coding: utf-8 -*-
"""Final template merge (parent-verified plan, strict dedup by subject).

Sources:
 A: 54 research metadata templates (lawyerai-research/templates.json) -> convert
 B: 39 ready API-schema templates (research/templates/*.json) -> take as-is
    17 of B overlap A by subject -> B REPLACES the A version (mapping below)
 C: 5 verified-excluded (franchise already in B; 4 new written here):
    energy-supply (ГК 539), insurance (ГК 927), lawsuit-reinstatement
    (ТК 394), tax-deduction-statement (НК 220)
 D: 10 pending (rent-land, exchange-contract, rent-annuity, free-use,
    surety, pledge-general, sale-llc-share, material-liability,
    fssp-application, prosecutor-complaint) — merged automatically when
    their files appear in research/templates/.
Expected unique total: 54 + 22 + 4 + 10 = 90 (parent counts 91 including
franchise twice; franchise is already in B, so the true unique count is 90).
Idempotent: re-running re-merges everything from sources.
"""
import importlib.util
import json
import os
import re
from collections import Counter

HOME = os.path.expanduser("~")
OUT = os.path.join(HOME, "workspace", "lawyerai", "backend", "templates")
B_DIR = os.path.join(HOME, "workspace", "lawyerai", "research", "templates")
RESEARCH_JSON = os.path.join(HOME, "workspace", "lawyerai-research",
                             "templates.json")
os.makedirs(OUT, exist_ok=True)

ACT_MAP = {
    "ГК РФ": "Гражданский кодекс РФ", "ГК": "Гражданский кодекс РФ",
    "ТК РФ": "Трудовой кодекс РФ", "ТК": "Трудовой кодекс РФ",
    "СК РФ": "Семейный кодекс РФ", "СК": "Семейный кодекс РФ",
    "ГПК РФ": "Гражданский процессуальный кодекс РФ",
    "АПК РФ": "Арбитражный процессуальный кодекс РФ",
    "НК РФ": "Налоговый кодекс РФ", "НК": "Налоговый кодекс РФ",
    "КоАП РФ": "Кодекс РФ об административных правонарушениях",
    "КоАП": "Кодекс РФ об административных правонарушениях",
    "ЖК РФ": "Жилищный кодекс РФ", "ЖК": "Жилищный кодекс РФ",
    "УПК РФ": "Уголовно-процессуальный кодекс РФ",
}


def parse_legal_basis(raw: str):
    out = []
    if not raw:
        return out
    raw = raw.replace("�", "").replace("Закон РФ №2300-1",
                                       "Закон РФ «О защите прав потребителей»")
    if "2300-1" in raw and "Защите прав потребителей" not in raw:
        raw = re.sub(r"Закон РФ[^,]*2300-1",
                     "Закон РФ «О защите прав потребителей»", raw)
    for seg in raw.split(";"):
        seg = seg.strip()
        if not seg:
            continue
        m = re.search(r"^(.*?)[,\s]*ст\.\s*(.+)$", seg)
        if not m:
            # segment without "ст." is a note, not a norm — skip it
            continue
        act_raw = m.group(1).strip().rstrip(",")
        act = ACT_MAP.get(act_raw, act_raw)
        for art in m.group(2).split(","):
            art = art.strip()
            if art:
                out.append({"act": act, "article": art})
    return out


def F(key, label, typ="text", req=True, ph="", hint="", val=None):
    d = {"key": key, "label": label, "type": typ, "required": req}
    if ph:
        d["placeholder"] = ph
    if hint:
        d["hint"] = hint
    if val:
        d["validation"] = val
    return d


def C(cid, title, text, cond=None):
    d = {"id": cid, "title": title, "text": text}
    if cond:
        d["condition"] = cond
    return d


STD = {
    "contract": [
        F("city", "Город составления", "text", True, "Москва"),
        F("date", "Дата документа", "date", True),
        F("party_a", "Сторона 1 — ФИО / наименование", "text", True,
          "Иванов Иван Иванович"),
        F("party_a_details", "Сторона 1 — реквизиты", "textarea", True,
          "Паспорт / ИНН, адрес"),
        F("party_b", "Сторона 2 — ФИО / наименование", "text", True,
          "Петров Пётр Петрович"),
        F("party_b_details", "Сторона 2 — реквизиты", "textarea", True,
          "Паспорт / ИНН, адрес"),
        F("subject", "Предмет договора", "textarea", True,
          "Что именно является предметом договора"),
        F("amount", "Сумма / цена", "sum", False, "100000", "", "sum"),
        F("term", "Срок", "text", False, "12 месяцев"),
    ],
    "claim": [
        F("city", "Город составления", "text", True, "Москва"),
        F("date", "Дата документа", "date", True),
        F("claimant", "Заявитель — ФИО", "text", True, "Иванов Иван Иванович"),
        F("claimant_address", "Заявитель — адрес и телефон", "text", True),
        F("respondent", "Ответчик / адресат — наименование", "text", True,
          'ООО «Пример»'),
        F("respondent_address", "Ответчик — адрес", "text", True),
        F("subject", "Суть нарушения / обстоятельства", "textarea", True),
        F("demand", "Требование", "textarea", True),
        F("amount", "Сумма требования", "sum", False, "0", "", "sum"),
        F("term_days", "Срок ответа, дней", "text", False, "10"),
    ],
    "lawsuit": [
        F("court", "Суд", "text", True, "Мировой судья судебного участка № 1"),
        F("plaintiff", "Истец — ФИО", "text", True, "Иванов Иван Иванович"),
        F("plaintiff_address", "Истец — адрес и телефон", "text", True),
        F("defendant", "Ответчик — ФИО / наименование", "text", True),
        F("defendant_address", "Ответчик — адрес", "text", True),
        F("circumstances", "Обстоятельства дела", "textarea", True),
        F("demand", "Исковые требования", "textarea", True),
        F("amount", "Цена иска", "sum", False, "0", "", "sum"),
        F("attachments", "Приложения", "textarea", False,
          "Копия паспорта, чеки, договор, претензия с ответом"),
    ],
    "statement": [
        F("city", "Город составления", "text", True, "Москва"),
        F("date", "Дата документа", "date", True),
        F("applicant", "Заявитель — ФИО", "text", True, "Иванов Иван Иванович"),
        F("applicant_address", "Заявитель — адрес и телефон", "text", True),
        F("addressee", "Адресат", "text", True, "Директору ООО «Пример»"),
        F("request", "Просьба / суть заявления", "textarea", True),
        F("basis", "Основание", "textarea", False),
    ],
}

CLAUSES = {
    "contract": [
        C("subject", "Предмет договора",
          "{party_a} и {party_b} заключили настоящий договор о следующем: {subject}."),
        C("price", "Цена и порядок расчётов",
          "Цена договора составляет {amount} рублей ({amount_words}). "
          "Оплата производится в порядке, согласованном сторонами.",
          "{amount}"),
        C("term", "Срок действия договора",
          "Настоящий договор вступает в силу с момента его подписания сторонами "
          "и действует в течение срока: {term}.", "{term}"),
        C("liability", "Ответственность сторон",
          "Сторона, не исполнившая или ненадлежащим образом исполнившая обязательства "
          "по настоящему договору, несёт ответственность в соответствии с законодательством "
          "Российской Федерации. Неустойка уплачивается в размере, установленном законом "
          "или настоящим договором."),
        C("termination", "Изменение и расторжение договора",
          "Изменение и расторжение настоящего договора возможны по соглашению сторон, "
          "а также в случаях, предусмотренных законом или настоящим договором."),
        C("disputes", "Порядок разрешения споров",
          "Споры, возникающие из настоящего договора, разрешаются путём переговоров, "
          "а при недостижении согласия — в судебном порядке в соответствии с "
          "законодательством Российской Федерации."),
        C("final", "Заключительные положения",
          "Настоящий договор составлен в двух экземплярах, имеющих равную юридическую "
          "силу, по одному для каждой из сторон."),
    ],
    "claim": [
        C("intro", "Претензия",
          "Я, {claimant}, обращаюсь к {respondent} в связи со следующим: {subject}."),
        C("demand", "Требование",
          "На основании изложенного требую: {demand}. "
          "Сумма требования: {amount} рублей ({amount_words}).", "{amount}"),
        C("deadline", "Срок рассмотрения",
          "Прошу рассмотреть настоящую претензию и удовлетворить требование в течение "
          "{term_days} дней с момента её получения.", "{term_days}"),
        C("court", "Последствия неудовлетворения",
          "В случае неудовлетворения требования в добровольном порядке я буду вынужден "
          "обратиться в суд с исковым заявлением, а также в контролирующие органы."),
    ],
    "lawsuit": [
        C("parties", "Стороны",
          "Истец: {plaintiff}, {plaintiff_address}. "
          "Ответчик: {defendant}, {defendant_address}. Цена иска: {amount} рублей."),
        C("facts", "Обстоятельства дела", "{circumstances}"),
        C("demand", "Исковые требования", "Прошу суд: {demand}."),
        C("apps", "Приложения", "К исковому заявлению прилагаются: {attachments}.",
          "{attachments}"),
    ],
    "statement": [
        C("intro", "Заявление",
          "Заявитель: {applicant}, {applicant_address}. Адресат: {addressee}."),
        C("request", "Просьба", "Прошу: {request}."),
        C("basis", "Основание", "Основание: {basis}.", "{basis}"),
    ],
}


def kind_for(category: str) -> str:
    if category in ("claims",):
        return "claim"
    if category in ("lawsuits",):
        return "lawsuit"
    if category in ("applications",):
        return "statement"
    return "contract"


def extra_fields(items, prefix, required):
    out = []
    for i, item in enumerate(items or [], 1):
        label = str(item).strip()
        if len(label) > 140:
            label = label[:137] + "…"
        typ = "date" if re.match(r"(?i)дата\b", label) else (
            "sum" if re.search(r"(?i)сумма|цена", label) else (
                "textarea" if len(label) > 55 else "text"))
        val = "date" if typ == "date" else ("sum" if typ == "sum" else None)
        out.append(F(f"{prefix}_{i}", label, typ, required,
                     hint="Укажите данные по этому пункту"))
        if val:
            out[-1]["validation"] = val
    return out


def details_clause(fields_extra):
    lines = [f"{f['label']}: {{{f['key']}}}" for f in fields_extra]
    return C("details", "Сведения по анкете", "\n".join(lines))


def convert_a(t, popularity):
    cat = t.get("category", "business")
    kind = kind_for(cat)
    fields = list(STD[kind])
    extra = extra_fields(t.get("required_fields", []), "req", True) + \
        extra_fields(t.get("optional_fields", []), "opt", False)
    fields += extra
    clauses = list(CLAUSES[kind])
    if extra:
        clauses.insert(len(clauses) - 1 if kind == "contract" else len(clauses),
                       details_clause(extra))
    basis = parse_legal_basis(t.get("legal_basis", ""))
    return {
        "slug": t["slug"], "title": t["title"], "category": cat,
        "version": 1,
        "description": (t.get("notes") or "")[:300],
        "subcategory": t.get("subcategory", ""),
        "legal_basis": basis,
        "fields": fields, "clauses": clauses,
        "variables": [f["key"] for f in fields],
        "popularity": popularity, "created_at": "2026-11-27",
        "source_url": t.get("source_url", "") or source_url_for(basis),
    }

RU_CAT = {"Бизнес": "business", "Семья": "family", "Наследство": "inheritance",
          "Недвижимость": "real_estate", "Претензии": "claims",
          "Заявления": "applications", "Иски": "lawsuits"}

# B slug -> A slug it replaces (same subject, verified by title)
OVERLAP = {
    "sale-flat": "dogovor-kupli-prodazhi-kvartiry",
    "gift-flat": "dogovor-dareniya-kvartiry",
    "rent-nonresidential": "dogovor-arendy-pomeshcheniya",
    "marriage-contract": "brachniy-dogovor",
    "alimony-agreement": "soglashenie-alimenty",
    "property-division": "soglashenie-razdel-imushchestva",
    "child-visitation": "soglashenie-o-detyah",
    "will": "zaveshchanie",
    "sale-car": "dogovor-kupli-prodazhi-avto",
    "loan-individual-receipt": "dogovor-zaema-fizlica",
    "claim-quality-goods": "pretenziya-tovar-nekachestvennyy",
    "lawsuit-debt": "isk-vzyskanie-dolga",
    "lawsuit-divorce": "isk-rastorzhenie-braka",
    "lawsuit-consumer": "isk-vozvrat-tovara",
    "resignation": "zayavlenie-uvolnenie-sobstvennoe",
    "vacation-request": "zayavlenie-otpusk",
    "rospotrebnadzor-complaint": "zhaloba-rospotrebnadzor",
}

PENDING_10 = ["rent-land", "exchange-contract", "rent-annuity", "free-use",
              "surety", "pledge-general", "sale-llc-share",
              "material-liability", "fssp-application", "prosecutor-complaint"]

PRAVO_URLS = {
    "Гражданский кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073575",
    "Трудовой кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102090695",
    "Семейный кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102058473",
    "Жилищный кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102091277",
    "Налоговый кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102071208",
    "Гражданский процессуальный кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102078919",
    "Кодекс РФ об административных правонарушениях": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102074277",
    "Уголовно-процессуальный кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073596",
    "Уголовный кодекс РФ": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102041891",
    "Закон РФ «О защите прав потребителей»": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102010731",
}


def source_url_for(basis):
    for b in basis or []:
        if b.get("act") in PRAVO_URLS:
            return PRAVO_URLS[b["act"]]
    return "https://pravo.gov.ru/"


def basis_text(basis):
    return ", ".join(f"{b.get('act', '')} ст. {b.get('article', '')}"
                     for b in basis or [])


def normalize_b(tpl, popularity):
    cat = RU_CAT.get(tpl.get("category"), tpl.get("category", "business"))
    basis = tpl.get("legal_basis", [])
    version = tpl.get("version", 1)
    if isinstance(version, str):
        try:
            version = int(version.split(".")[0])
        except ValueError:
            version = 1
    return {
        "slug": tpl["slug"], "title": tpl["title"], "category": cat,
        "version": version,
        "description": f"{tpl['title']}. Правовое основание: {basis_text(basis)}.",
        "legal_basis": basis,
        "fields": tpl["fields"], "clauses": tpl["clauses"],
        "variables": [f["key"] for f in tpl["fields"]],
        "popularity": popularity, "created_at": "2026-11-27",
        "source_url": tpl.get("source_url") or source_url_for(basis),
    }


# --- C: 4 verified-excluded templates (franchise already in B) ---
GK = "Гражданский кодекс РФ"
TK = "Трудовой кодекс РФ"
NK = "Налоговый кодекс РФ"


def LB(act, article):
    return {"act": act, "article": article}


EXTRA_C = [
    {
        "slug": "energy-supply", "title": "Договор энергоснабжения",
        "category": "business", "version": 1,
        "description": "Договор энергоснабжения. Правовое основание: ГК РФ ст. 539, 540, 541, 542, 544, 546, 547.",
        "legal_basis": [LB(GK, "539"), LB(GK, "540"), LB(GK, "541"), LB(GK, "542"),
                        LB(GK, "544"), LB(GK, "546"), LB(GK, "547")],
        "fields": [
            F("city", "Город составления", "text", True, "Москва"),
            F("date", "Дата документа", "date", True),
            F("supplier", "Энергоснабжающая организация", "text", True, 'АО «Энергосбыт»'),
            F("supplier_details", "Реквизиты энергоснабжающей организации", "textarea", True),
            F("consumer", "Абонент — ФИО / наименование", "text", True),
            F("consumer_details", "Реквизиты абонента", "textarea", True),
            F("object_address", "Адрес энергопринимающего устройства", "text", True),
            F("capacity", "Максимальная мощность, кВт", "text", False, "15"),
            F("amount", "Тариф / цена", "sum", False, "0", "", "sum"),
            F("term", "Срок действия договора", "text", False, "1 год"),
        ],
        "clauses": [
            C("subject", "Предмет договора",
              "Энергоснабжающая организация {supplier} обязуется подавать абоненту "
              "{consumer} через присоединённую сеть электрическую энергию, а абонент "
              "обязуется оплачивать принятую энергию. Энергопринимающее устройство "
              "абонента находится по адресу: {object_address}."),
            C("quantity", "Количество и качество энергии",
              "Количество поданной энергии определяется по показаниям приборов учёта. "
              "Качество подаваемой энергии должно соответствовать требованиям, установленным "
              "законом и иными правовыми актами."),
            C("payment", "Учёт и оплата энергии",
              "Оплата энергии производится за фактически принятое абонентом количество "
              "энергии в соответствии с данными учёта энергии. Цена: {amount} рублей "
              "({amount_words}).", "{amount}"),
            C("term", "Срок действия договора",
              "Настоящий договор вступает в силу с момента подписания и действует в течение "
              "срока: {term}.", "{term}"),
            C("liability", "Ответственность сторон",
              "В случае неисполнения или ненадлежащего исполнения обязательств стороны "
              "несут ответственность в соответствии с законодательством Российской Федерации."),
            C("termination", "Изменение и расторжение договора",
              "Перерыв в подаче, прекращение или ограничение подачи энергии допускаются "
              "только в случаях, предусмотренных законом или настоящим договором."),
            C("disputes", "Порядок разрешения споров",
              "Споры разрешаются путём переговоров, а при недостижении согласия — в судебном порядке."),
            C("final", "Заключительные положения",
              "Настоящий договор составлен в двух экземплярах, имеющих равную юридическую силу."),
        ],
        "source_url": PRAVO_URLS[GK],
    },
    {
        "slug": "insurance", "title": "Договор страхования",
        "category": "business", "version": 1,
        "description": "Договор страхования (имущественное и личное). Правовое основание: ГК РФ ст. 927, 929, 930, 934, 940, 942, 955.",
        "legal_basis": [LB(GK, "927"), LB(GK, "929"), LB(GK, "930"), LB(GK, "934"),
                        LB(GK, "940"), LB(GK, "942"), LB(GK, "955")],
        "fields": [
            F("city", "Город составления", "text", True, "Москва"),
            F("date", "Дата документа", "date", True),
            F("insurer", "Страховщик — наименование", "text", True),
            F("insurer_details", "Реквизиты страховщика", "textarea", True),
            F("policyholder", "Страхователь — ФИО / наименование", "text", True),
            F("policyholder_details", "Реквизиты страхователя", "textarea", True),
            F("object", "Объект страхования", "textarea", True),
            F("insured_sum", "Страховая сумма", "sum", True, "1000000", "", "sum"),
            F("premium", "Страховая премия", "sum", True, "10000", "", "sum"),
            F("term", "Срок действия договора", "text", False, "1 год"),
            F("beneficiary", "Выгодоприобретатель", "text", False),
        ],
        "clauses": [
            C("subject", "Предмет договора",
              "Страховщик {insurer} обязуется за страховую премию при наступлении страхового "
              "случая возместить страхователю {policyholder} или выгодоприобретателю причинённые "
              "вследствие этого события убытки в пределах страховой суммы. Объект страхования: {object}."),
            C("sum", "Страховая сумма и премия",
              "Страховая сумма составляет {insured_sum} рублей ({insured_sum_words}). "
              "Страховая премия составляет {premium} рублей ({premium_words})."),
            C("event", "Страховой случай",
              "Страховым случаем признаётся совершившееся событие, предусмотренное договором "
              "страхования, с наступлением которого возникает обязанность страховщика произвести "
              "страховую выплату."),
            C("payment", "Страховая выплата",
              "Страховая выплата производится страховщиком в срок, установленный договором, "
              "после получения всех необходимых документов, подтверждающих наступление страхового случая."),
            C("term", "Срок действия договора",
              "Настоящий договор вступает в силу с момента уплаты страховой премии и действует "
              "в течение срока: {term}.", "{term}"),
            C("termination", "Досрочное прекращение договора",
              "Договор страхования прекращается в случаях, предусмотренных законом или настоящим "
              "договором, в том числе при неуплате очередного страхового взноса."),
            C("disputes", "Порядок разрешения споров",
              "Споры разрешаются путём переговоров, а при недостижении согласия — в судебном порядке."),
            C("final", "Заключительные положения",
              "Настоящий договор составлен в двух экземплярах, имеющих равную юридическую силу."),
        ],
        "source_url": PRAVO_URLS[GK],
    },
    {
        "slug": "lawsuit-reinstatement", "title": "Исковое заявление о восстановлении на работе",
        "category": "lawsuits", "version": 1,
        "description": "Иск о восстановлении на работе и взыскании среднего заработка за время вынужденного прогула. Правовое основание: ТК РФ ст. 391, 392, 394; ГПК РФ ст. 131, 132.",
        "legal_basis": [LB(TK, "391"), LB(TK, "392"), LB(TK, "394"),
                        LB("Гражданский процессуальный кодекс РФ", "131"),
                        LB("Гражданский процессуальный кодекс РФ", "132")],
        "fields": [
            F("court", "Суд", "text", True, "Районный суд г. Махачкалы"),
            F("plaintiff", "Истец — ФИО", "text", True),
            F("plaintiff_address", "Истец — адрес и телефон", "text", True),
            F("defendant", "Ответчик — наименование работодателя", "text", True),
            F("defendant_address", "Ответчик — адрес", "text", True),
            F("position", "Должность истца", "text", True),
            F("dismissal_date", "Дата увольнения", "date", True),
            F("dismissal_order", "Приказ об увольнении — номер и дата", "text", True),
            F("circumstances", "Обстоятельства дела", "textarea", True,
              "Укажите, почему увольнение незаконно"),
            F("demand", "Исковые требования", "textarea", True,
              "Восстановить на работе, взыскать средний заработок за время вынужденного прогула, компенсировать моральный вред"),
            F("amount", "Цена иска (средний заработок)", "sum", False, "0", "", "sum"),
            F("attachments", "Приложения", "textarea", False,
              "Трудовой договор, приказ об увольнении, трудовая книжка, расчёт среднего заработка"),
        ],
        "clauses": [
            C("parties", "Стороны",
              "Истец: {plaintiff}, {plaintiff_address}. Ответчик: {defendant}, {defendant_address}."),
            C("facts", "Обстоятельства дела",
              "Истец работал у ответчика в должности {position}. Приказом {dismissal_order} "
              "истец был уволен {dismissal_date}. Обстоятельства дела: {circumstances}."),
            C("law", "Правовое обоснование",
              "В соответствии со ст. 394 Трудового кодекса РФ в случае признания увольнения "
              "незаконным работник должен быть восстановлен на прежней работе органом, "
              "рассматривающим индивидуальный трудовой спор. Орган, рассматривающий спор, "
              "принимает решение о выплате работнику среднего заработка за всё время "
              "вынужденного прогула."),
            C("demand", "Исковые требования", "Прошу суд: {demand}."),
            C("apps", "Приложения", "К исковому заявлению прилагаются: {attachments}.",
              "{attachments}"),
        ],
        "source_url": PRAVO_URLS[TK],
    },
    {
        "slug": "tax-deduction-statement", "title": "Заявление на имущественный налоговый вычет",
        "category": "applications", "version": 1,
        "description": "Заявление в налоговый орган о предоставлении имущественного налогового вычета при покупке жилья. Правовое основание: НК РФ ст. 220.",
        "legal_basis": [LB(NK, "220")],
        "fields": [
            F("tax_office", "Налоговый орган", "text", True, "ИФНС России по г. Махачкале"),
            F("applicant", "Заявитель — ФИО", "text", True),
            F("applicant_inn", "ИНН заявителя", "inn", True, "050000000000", "", "inn"),
            F("applicant_address", "Заявитель — адрес и телефон", "text", True),
            F("property_address", "Адрес приобретённого жилья", "text", True),
            F("purchase_price", "Стоимость жилья по договору", "sum", True, "3000000", "", "sum"),
            F("deduction_amount", "Сумма вычета", "sum", True, "2000000", "", "sum"),
            F("tax_year", "Налоговый период (год)", "text", True, "2025"),
            F("bank_details", "Банковские реквизиты для возврата", "textarea", False),
        ],
        "clauses": [
            C("intro", "Заявление",
              "Заявитель: {applicant}, ИНН {applicant_inn}, {applicant_address}. "
              "Адресат: {tax_office}."),
            C("request", "Просьба",
              "Прошу предоставить мне имущественный налоговый вычет по налогу на доходы "
              "физических лиц за {tax_year} год в связи с приобретением жилого помещения "
              "по адресу: {property_address}."),
            C("amount", "Сумма вычета",
              "Стоимость приобретённого жилья составила {purchase_price} рублей "
              "({purchase_price_words}). Сумма заявляемого вычета: {deduction_amount} рублей "
              "({deduction_amount_words})."),
            C("refund", "Возврат налога",
              "Прошу возвратить излишне уплаченный налог на доходы физических лиц на счёт: "
              "{bank_details}.", "{bank_details}"),
            C("apps", "Приложения",
              "К заявлению прилагаются: договор купли-продажи, акт приёма-передачи, платёжные "
              "документы, выписка из ЕГРН, справка 2-НДФЛ."),
        ],
        "source_url": PRAVO_URLS[NK],
    },
]


# Short placeholder-only clauses found in source templates are enriched
# with real text here (so re-running the merge keeps the fixes).
CLAUSE_FIXES = {
    ("child-visitation", "travel_clause"): "Выезды и поездки: {travel}. Поездки ребёнка за пределы места жительства согласовываются родителями заранее.",
    ("isk-vzyskanie-alimentov", "facts"): "Обстоятельства дела: {circumstances}. Ответчик не исполняет обязанность по содержанию несовершеннолетних детей.",
    ("isk-vzyskanie-alimentov", "demand"): "Прошу суд: {demand}. Взыскать с ответчика алименты на содержание детей в размере, установленном законом.",
    ("lawsuit-reinstatement", "demand"): "Прошу суд: {demand}. Восстановить истца на работе и взыскать средний заработок за время вынужденного прогула.",
    ("police-report", "suspect_clause"): "Сведения о лице, совершившем преступление: {suspect}.",
    ("termination-agreement", "return_clause"): "Возврат имущества: {return_property}. При расторжении договора стороны возвращают друг другу полученное по договору.",
    ("will", "conditions_clause"): "Условия завещания: {conditions}. Завещание может содержать условия, не противоречащие закону.",
    ("zayavlenie-rabotodatelyu", "request"): "Прошу: {request}. Прошу рассмотреть настоящее заявление в установленный законом срок.",
    ("zayavlenie-rabotodatelyu", "basis"): "Основание: {basis}. К заявлению прилагаются подтверждающие документы.",
}


def apply_clause_fixes(tpl):
    for c in tpl.get("clauses", []):
        fixed = CLAUSE_FIXES.get((tpl["slug"], c["id"]))
        if fixed:
            c["text"] = fixed
    return tpl


def main():
    all_tpl = {}
    stats = {}

    # B: 39 ready API templates
    b_files = sorted(f for f in os.listdir(B_DIR) if f.endswith(".json"))
    for i, name in enumerate(b_files):
        with open(os.path.join(B_DIR, name), encoding="utf-8") as f:
            tpl = json.load(f)
        norm = normalize_b(tpl, 100 - i)
        all_tpl[norm["slug"]] = norm
    stats["B_api"] = len(b_files)
    pending_present = [s for s in PENDING_10 if s in all_tpl]
    stats["D_pending_present"] = len(pending_present)
    stats["D_pending_missing"] = [s for s in PENDING_10 if s not in all_tpl]

    # A: 54 research templates, minus the 17 replaced by B
    with open(RESEARCH_JSON, encoding="utf-8") as f:
        research = json.load(f)
    replaced_a = set(OVERLAP.values())
    n_a = 0
    for i, t in enumerate(research["templates"]):
        if t["slug"] in replaced_a:
            continue
        if t["slug"] in all_tpl:
            print("DUPLICATE slug skipped:", t["slug"])
            continue
        all_tpl[t["slug"]] = convert_a(t, 60 - i)
        n_a += 1
    stats["A_converted"] = n_a
    stats["A_replaced_by_B"] = len(replaced_a)

    # C: 4 verified-excluded (franchise already in B)
    n_c = 0
    for tpl in EXTRA_C:
        tpl = dict(tpl)
        tpl.setdefault("popularity", 30)
        tpl.setdefault("created_at", "2026-11-27")
        tpl["variables"] = [f["key"] for f in tpl["fields"]]
        if tpl["slug"] in all_tpl:
            print("DUPLICATE slug skipped:", tpl["slug"])
            continue
        all_tpl[tpl["slug"]] = tpl
        n_c += 1
    stats["C_new"] = n_c

    # validate + write
    problems = []
    for slug, tpl in sorted(all_tpl.items()):
        apply_clause_fixes(tpl)
        if not tpl.get("fields") or not tpl.get("clauses"):
            problems.append(f"{slug}: empty fields/clauses")
        if not tpl.get("legal_basis"):
            problems.append(f"{slug}: no legal_basis")
        if not tpl.get("source_url"):
            problems.append(f"{slug}: no source_url")
        keys = {f["key"] for f in tpl["fields"]}
        for f in tpl["fields"]:
            if not all(k in f for k in ("key", "label", "type", "required")):
                problems.append(f"{slug}: bad field {f}")
            if f["type"] not in ("text", "date", "sum", "inn", "email", "phone",
                                 "textarea", "select", "checkbox", "passport"):
                problems.append(f"{slug}: bad field type {f['type']}")
        for c in tpl["clauses"]:
            if not all(k in c for k in ("id", "title", "text")):
                problems.append(f"{slug}: bad clause {c}")
            for var in re.findall(r"\{([a-zA-Z0-9_]+)\}", c["text"]):
                if var not in keys and var not in ("amount_words", "city", "date"):
                    # allow {field}_words for any sum field
                    if not (var.endswith("_words") and
                            var[:-6] in keys):
                        problems.append(f"{slug}: clause {c['id']} unknown var {{{var}}}")
        with open(os.path.join(OUT, slug + ".json"), "w", encoding="utf-8") as f:
            json.dump(tpl, f, ensure_ascii=False, indent=2)
    cats = Counter(t["category"] for t in all_tpl.values())
    print("STATS:", stats)
    print("TOTAL:", len(all_tpl))
    print("by category:", dict(cats))
    print("PROBLEMS:", len(problems))
    for p in problems[:80]:
        print(" -", p)


if __name__ == "__main__":
    main()
