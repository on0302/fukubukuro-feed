#!/usr/bin/env python3
"""feed.json を作る: base.json + additions.json → enrich.json(空欄だけ) → overrides.json(上書き)。

python3 build.py          feed.json を書き出す
python3 build.py --test   自己テストだけ
入力に誤りがあれば何も書かずに止まる(型違いが1つでもあると、アプリは feed 全体を読めない)。
"""
import copy, datetime, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
DATES = {"startAt", "endAt", "resultAt", "saleAt", "payBy", "verifiedAt", "receiveEndAt", "voucherExpiresAt"}
TIMES = {"startTime", "endTime", "resultTime", "saleTime", "payByTime"}
INTS = {"price", "priceMax", "limitTotal"}
TEXTS = {"id", "companyId", "name", "contents", "officialUrl", "brand", "shipping", "requirement", "imageUrl"}
CHOICES = {
    "channel": {"抽選", "先着", "予約", "店頭", "ネット"},
    "kind": {"product", "meta", "portal"},
    "category": {"food", "fashion", "living", "restaurant", "digital", "cosme", "sports", "kids", "hobby", "other", "pet", "books"},
    "method": {"抽選", "先着", "予約"},
    "place": {"ネット", "店頭", "両方"},
    "status": {"soldout", "canceled", "postponed"},
}
DETAILS = {"items", "prices", "howToBuy", "conditions", "receive", "sizes"}
REQUIRED = ("id", "companyId", "name", "channel", "officialUrl")
COMPANY = ("id", "name", "genre", "color", "officialUrl", "category")
MAX_DROP = 0.9  # 前回の件数のこの割合を下回ったら公開しない


def is_date(v):
    try:
        return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)) and bool(datetime.date.fromisoformat(v))
    except (TypeError, ValueError):
        return False


def problem(k, v):
    """値の誤り。無ければ None。null は「空欄」として許す。"""
    if v is None:
        return None
    if k in DATES:
        ok = is_date(v)
    elif k in TIMES:
        ok = isinstance(v, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v)
    elif k in INTS:
        ok = type(v) is int and (v >= 0 or (k == "priceMax" and v == -1))
    elif k == "imageUrl":  # その福袋の画像。"" はページの画像を使わない指定
        ok = isinstance(v, str) and (v == "" or v.startswith("https://"))
    elif k in TEXTS:
        ok = isinstance(v, str)
    elif k in CHOICES:
        ok = isinstance(v, str) and v in CHOICES[k]
    elif k == "details":
        ok = isinstance(v, dict) and set(v) <= DETAILS and all(isinstance(x, str) for x in v.values())
    else:
        return "知らない項目"
    return None if ok else "値が不正"


def merge(base, additions, enrich, overrides):
    bags = [copy.deepcopy(b) for b in base["bags"] + additions["bags"]]
    companies = list(base["companies"])
    known = {c["id"] for c in companies}
    companies += [c for c in additions["companies"] if c["id"] not in known]
    by = {b["id"]: b for b in bags}
    errors = []
    for i, p in enrich["bags"].items():
        if i not in by:
            errors.append(f"enrich.json: 知らない id {i}")
            continue
        for k, v in p.items():
            if by[i].get(k) in (None, ""):
                by[i][k] = v
    for i, p in overrides["bags"].items():
        if i not in by:
            errors.append(f"overrides.json: 知らない id {i}")
            continue
        by[i].update(p.get("set", {}))
        if is_date(p.get("verifiedAt")) and p["verifiedAt"] > (by[i].get("verifiedAt") or ""):
            by[i]["verifiedAt"] = p["verifiedAt"]
    return companies, bags, errors


def validate(companies, bags):
    errors = []
    for label, rows in (("会社", companies), ("福袋", bags)):
        seen = set()
        for r in rows:
            if r.get("id") in seen:
                errors.append(f"{label}の id が重複: {r.get('id')}")
            seen.add(r.get("id"))
    ids = {c.get("id") for c in companies}
    for c in companies:
        errors += [f"会社 {c.get('id')}: {k} が不正" for k in COMPANY if not isinstance(c.get(k), str) and not (k == "category" and c.get(k) is None)]
    for b in bags:
        i = b.get("id")
        errors += [f"{i}: {k} が無い" for k in REQUIRED if not b.get(k)]
        errors += [f"{i}: {k}={v!r} {e}" for k, v in b.items() if (e := problem(k, v))]
        if b.get("companyId") not in ids:
            errors.append(f"{i}: 会社 {b.get('companyId')} が無い")
        if not str(b.get("officialUrl")).startswith(("https://", "http://")):
            errors.append(f"{i}: officialUrl が不正")
        if is_date(b.get("startAt")) and is_date(b.get("endAt")) and b["startAt"] > b["endAt"]:
            errors.append(f"{i}: 開始が締切より後")
    return errors


def test():
    bag = {"id": "a", "companyId": "c", "name": "n", "price": 1, "channel": "予約", "officialUrl": "https://x", "verifiedAt": "2026-12-01"}
    co = dict.fromkeys(COMPANY, "c")
    run = lambda e={}, o={}, more=[]: merge({"companies": [co], "bags": [bag]}, {"companies": [co], "bags": more}, {"bags": e}, {"bags": o})
    cs, bs, err = run({"a": {"price": 9, "status": "soldout"}}, {"a": {"set": {"endAt": "2026-12-31"}, "verifiedAt": "2026-12-05"}})
    assert not err and not validate(cs, bs) and len(cs) == 1
    assert (bs[0]["price"], bs[0]["status"], bs[0]["endAt"], bs[0]["verifiedAt"]) == (1, "soldout", "2026-12-31", "2026-12-05")
    assert "endAt" not in bag                                                     # 入力を書き換えない
    assert run({"zz": {}})[2] and run({}, {"zz": {}})[2]                          # 知らない id
    assert validate(*run(more=[bag])[:2])                                         # id の重複
    for k, v in {"price": "1", "endAt": "2026-02-30", "endTime": "24:00", "status": "x", "details": {"items": 1}, "note": "x"}.items():
        assert validate([co], [{**bag, k: v}]), k
    assert not validate([co], [{**bag, "imageUrl": ""}]) and validate([co], [{**bag, "imageUrl": "http://x"}])
    assert validate([co], [{**bag, "startAt": "2027-01-02", "endAt": "2027-01-01"}])


def main():
    test()
    if "--test" in sys.argv:
        return print("test ok")
    load = lambda n: json.loads((HERE / n).read_text(encoding="utf-8"))
    base = load("base.json")
    companies, bags, errors = merge(base, load("additions.json"), load("enrich.json"), load("overrides.json"))
    errors += validate(companies, bags)
    out = HERE / "feed.json"
    before = len(json.loads(out.read_text(encoding="utf-8"))["bags"]) if out.exists() else 0
    if len(bags) < before * MAX_DROP:
        errors.append(f"件数が減りすぎ: {before} → {len(bags)}")
    if errors:
        sys.exit("公開しません:\n" + "\n".join(errors[:50]))
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).isoformat(timespec="seconds")
    feed = {"version": 1, "season": base["season"], "generatedAt": now, "nextUrl": None, "companies": companies, "bags": bags}
    out.write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"feed.json: {len(companies)}社 {len(bags)}件(前回 {before}件)")


if __name__ == "__main__":
    main()
