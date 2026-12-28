"""Validate V2 evidence and its rendered bindings. No browser dependency for JSON checks."""
import argparse
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


def decimal(raw):
    value = Decimal(str(raw))
    if not value.is_finite() or (value and abs(value.adjusted()) > 60):
        raise ValueError("Expected finite in-range value")
    return value


def display(fact):
    raw = fact["value"]
    if raw is None:
        return "Not reported"
    value = decimal(raw)
    digits = fact.get("precision")
    if digits is not None:
        if type(digits) is not int or not 0 <= digits <= 16:
            raise ValueError("precision must be 0 to 16")
        rounded = value.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        if value and not rounded:
            raise ValueError("precision hides a nonzero value")
        value = rounded
    fmt = ",f" if fact.get("grouping", False) else "f"
    return fact.get("prefix", "") + format(value, fmt) + fact.get("suffix", fact["unit"] if fact["unit"] in ("%", "pp") else "")


def basis(fact):
    return tuple(str(fact.get(k, "")) for k in ("unit", "currency", "scale", "basis"))


def compute(op, args):
    if op == "sum":
        return sum(args, Decimal(0))
    a, b = args
    if op == "difference":
        return a - b
    if op == "change":
        if b <= 0 or a < 0:
            raise ValueError("undefined or sign-changing growth baseline")
        return (a - b) * 100 / b
    if op in ("ratio", "share"):
        if not b:
            raise ValueError("zero denominator")
        return a * (100 if op == "share" else 1) / b
    raise ValueError("unknown operation " + str(op))


def validate(data):
    """Return all independent errors where possible. Values are never auto-corrected."""
    errors = []
    try:
        sources, facts = data["sources"], data["facts"]
        if not facts or not sources:
            return ["Provide facts and sources"]
        for key, src in sources.items():
            if not src.get("label") or not src.get("locator"):
                errors.append(f"{key} needs a source label and locator")
        done = set()

        def resolve(key, chain=()):
            if key in chain:
                raise ValueError("circular dependency " + key)
            f = facts[key]
            if key in done:
                return
            if not re.fullmatch(r"[a-zA-Z][\w.-]*", key) or not f.get("unit"):
                raise ValueError("use stable IDs and specify unit")
            display(f)
            if "op" not in f:
                if f.get("source") not in sources:
                    raise ValueError("unknown source")
            else:
                ids = f["inputs"]
                if not ids or not isinstance(ids, list):
                    raise ValueError("missing inputs")
                for dep in ids:
                    resolve(dep, chain + (key,))
                items = [facts[i] for i in ids]
                if len({basis(item) for item in items}) != 1:
                    raise ValueError("incompatible input units, currencies, scales or bases")
                for prop in ("duration", "scope"):
                    if len({item.get(prop) for item in items}) > 1:
                        raise ValueError("incompatible " + prop)
                op = f["op"]
                if op in ("sum", "share", "ratio"):
                    for prop in ("scenario", "period"):
                        if len({item.get(prop) for item in items}) > 1 and not f.get("comparison"):
                            raise ValueError("declare cross-period or scenario comparison")
                if op in ("change", "share") and f["unit"] != "%":
                    raise ValueError("expected percent output")
                if op in ("sum", "difference") and basis(f) != basis(items[0]):
                    if not (op == "difference" and items[0]["unit"] == "%" and f["unit"] == "pp"):
                        raise ValueError("result basis differs from input")
                v = compute(op, [decimal(item["value"]) for item in items])
                if "precision" in f:
                    v = v.quantize(Decimal(1).scaleb(-f["precision"]), rounding=ROUND_HALF_UP)
                if v != decimal(f["value"]):
                    raise ValueError(f"expected {v}, found {f['value']}")
            done.add(key)

        for key in facts:
            try:
                resolve(key)
            except (KeyError, ValueError, InvalidOperation, TypeError) as exc:
                errors.append(f"{key}: {exc}")
        seen = set()
        for g in data.get("groups", []):
            gid, kind, ids = g["id"], g["kind"], g["members"]
            if gid in seen or not ids or len(ids) != len(set(ids)):
                errors.append(f"{gid}: duplicate group, duplicate members or empty group")
            seen.add(gid)
            if kind in ("rates", "overlap", "gross", "net", "partial"):
                for key in ids:
                    if key not in facts:
                        errors.append(f"{gid}: unknown fact {key}")
                continue
            if kind not in ("whole", "bridge"):
                errors.append(f"{gid}: unknown relationship {kind}")
                continue
            fs = [facts[k] for k in ids]
            if len({basis(f) for f in fs}) != 1:
                errors.append(f"{gid}: incompatible basis")
            vals = [decimal(f["value"]) for f in fs]
            if kind == "whole":
                if any(v < 0 for v in vals):
                    errors.append(f"{gid}: negative part")
                if len({(f.get("period"), f.get("scenario")) for f in fs}) != 1:
                    errors.append(f"{gid}: inconsistent period or scenario")
                target = decimal(g.get("total", 100 if fs[0]["unit"] == "%" else None))
                actual = sum(vals)
            else:
                if len(ids) < 3:
                    errors.append(f"{gid}: bridge needs start, movements and end")
                target, actual = vals[-1], sum(vals[:-1])
            if target != actual:
                errors.append(f"{gid}: {actual} vs {target}, residual {target - actual}")
        for key, claim in data.get("claims", {}).items():
            if not claim.get("text") or not claim.get("facts") or any(i not in done for i in claim["facts"]):
                errors.append(f"{key}: claim missing evidence")
            if claim.get("kind") == "causal" and claim.get("evidence") not in sources:
                errors.append(f"{key}: causal claim needs an explicit evidence source")
    except (TypeError, KeyError, ValueError, AttributeError, InvalidOperation) as exc:
        errors.append("invalid data record: " + str(exc))
    return errors


_BINDINGS = r"""selector => {
 const root=document.querySelector(selector);
 const records=[...document.querySelectorAll('script#aiz-data')];
 const rows=[...root.querySelectorAll('[data-fact],[data-calc],[data-source],[data-claim]')].map(e=>{
   const field=['fact','calc','claim','source'].find(k=>e.dataset[k]!==undefined);
   return [field,e.dataset[field],e.textContent.trim(),e.closest('[data-section-id]')?.dataset.sectionId||'main',
      e.getClientRects().length>0 && getComputedStyle(e).visibility!=='hidden'];
 });
 const charts=[...root.querySelectorAll('[data-chart],[data-ids]')].map(e=>({
    type:e.dataset.chart,ids:e.dataset.ids||'',xs:e.dataset.xIds||'',
    error:e.dataset.chartError,ready:e.dataset.canvasReady,
    marks:[...e.querySelectorAll('[data-mark]')].map(m=>[m.dataset.mark,m.dataset.value,
       m.dataset.measure ? parseFloat(m.getAttribute(m.dataset.measure)) : null]),
    labels:[...e.querySelectorAll('[data-label-id]')].map(m=>[m.dataset.labelId,m.textContent])
 }));
 return {v:root.dataset.aizVersion,records:records.map(e=>e.textContent),rows,charts};
}"""


def check_document(page, selector):
    state = page.evaluate(_BINDINGS, selector)
    errors = []

    def report(message, rule="data-integrity", level="ERROR"):
        errors.append(dict(level=level, rule=rule, message=message, where=selector, text=""))

    if not state["records"]:
        if state["rows"] or any(c["ids"] for c in state["charts"]):
            report("Linked data requires #aiz-data")
        elif state["v"] != "2":
            report("Legacy document. Visual checks only, no verified data bindings.", "legacy", "WARN")
        return errors
    if len(state["records"]) != 1:
        report("Expected a single #aiz-data record")
        return errors
    try:
        data = json.loads(state["records"][0])
        for message in validate(data):
            report(message)
        if errors:
            return errors
        facts = data["facts"]
        cited = set()
        for field, key, text, section, visible in state["rows"]:
            if field == "source":
                if key not in data["sources"] or not text or not visible:
                    report(f"{section}: missing source {key}")
                else:
                    cited.add(key)
                continue
            expected = data["claims"][key]["text"] if field == "claim" else display(facts[key])
            if text != expected:
                report(f"{section}/{key}: expected {expected!r}, found {text!r}")
        for key in data["sources"].keys() - cited:
            report("Missing visible citation " + key)
        for chart in state["charts"]:
            if chart["error"]:
                report(chart["error"], "chart-data")
            if not chart["ids"]:
                continue
            ids = [i.strip() for i in chart["ids"].split(",")]
            if len({basis(facts[i]) for i in ids}) > 1:
                report("Mixed chart bases")
            kind = chart["type"]
            if kind in ("segmented", "waffle", "pie", "donut", "waterfall"):
                group = "bridge" if kind == "waterfall" else "whole"
                if not any(g["kind"] == group and g["members"] == ids for g in data.get("groups", [])):
                    report(f"{kind}: missing ordered {group} group")
            marks = chart["marks"]
            if chart["ready"] != "true" or {m[0] for m in marks} != {i for i in ids if facts[i]["value"] is not None}:
                report(f"{kind}: missing or stale marks")
            labels = dict(chart["labels"])
            for i in ids:
                if labels.get(i) != display(facts[i]):
                    report(f"{kind}: label mismatch for {i}")
            ratios = []
            for key, val, length in marks:
                v = decimal(facts[key]["value"])
                if decimal(val) != v:
                    report(f"{kind}: stale geometry {key}")
                if length is not None:
                    if v:
                        ratios.append(length / float(abs(v)))
                    elif length:
                        report(f"{kind}: nonzero length for zero")
            if ratios and (min(ratios) <= 0 or max(ratios) > min(ratios) * 1.00001):
                report(f"{kind}: inconsistent mark scale")
    except (ValueError, KeyError, InvalidOperation, TypeError, ArithmeticError) as exc:
        report("Invalid data binding: " + str(exc))
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json", type=Path)
    problems = validate(json.loads(parser.parse_args().json.read_text(encoding="utf-8-sig")))
    print(json.dumps(problems, indent=2))
    raise SystemExit(1 if problems else 0)
