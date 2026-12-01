#!/usr/bin/env python3
"""Env-independent validity gate for the GTM template (.tpl).

Checks that would have caught the empty-access_globals / malformed-JSON class of
bug BEFORE the Community Template Gallery picks up a commit:

  1. Every JSON-bearing section (___INFO___, ___TEMPLATE_PARAMETERS___,
     ___WEB_PERMISSIONS___) parses as valid JSON.
  2. Every window-access API path used in the sandboxed JS
     (callInWindow / copyFromWindow / setInWindow / createQueue / aliasInWindow)
     has its FULL dotted path granted in access_globals with the operation that
     API needs (callInWindow -> execute, copyFromWindow -> read, setInWindow ->
     write, createQueue -> read+write, aliasInWindow -> write on the target and
     read on the source). GTM matches the full path EXACTLY: its runtime checker
     is `executeKeys.indexOf(path) > -1` (read verbatim from a live gtm.js on
     2026-09-28), so a grant on `tapper` does NOT cover `tapper.init`. The old
     root-only check passed a template that could never call tapper.init.
     A non-literal path argument fails, because it cannot be verified.
  3. Every require()'d API that needs a permission has that permission granted
     (injectScript -> inject_script, callInWindow -> access_globals,
      logToConsole -> logging).
  4. ___INFO___ carries 1-3 Community Template Gallery categories.
  5. LEAST PRIVILEGE (a merge to main is a Gallery release into every
     installer's site, so a widened grant must turn CI red, not ship green):
       - the access_globals keys granted for each operation EQUAL the literal
         paths the JS uses with that operation (no extra keys);
       - the inject_script URLs EQUAL the literal http(s) URLs in the JS, and
         none contains a wildcard;
       - logging environments is exactly "debug";
       - no permission is granted that no require()'d API needs.
  6. With --metadata metadata.yaml: the version the Gallery serves (the FIRST
     `sha:` in metadata.yaml) is a commit reachable from HEAD whose
     template.tpl is byte-identical to the one being validated. A template
     change that never reaches metadata.yaml never reaches the Gallery (the
     2026-06-27 grant fix sat on main for three months that way).

  7. FILE FORMAT the Gallery importer reads (a version that fails to parse
     never replaces the listing, and the Status page says only "Failed to
     parse the TPL content please re-export from the template editor"):
       - the file starts with the UTF-8 byte order mark, has no carriage
         returns, and holds the seven sections once each, in the template
         editor's order, spaced as the editor writes them (three line breaks
         before a marker, two after, three at the end of the file);
       - ___TESTS___ is the YAML subset the editor writes. A scenario name
         with ": " or " #" in it must be quoted (an unquoted one is invalid
         YAML: 16 scenario names shipped that way). Checked line by line with
         the standard library; when PyYAML is installed the section is also
         parsed with it.

All JS scans run on the sandboxed JS with // and /* */ comments stripped, so
a path, API or URL that appears only in a comment is ignored.

Pure stdlib (python3 only). No network, no secrets, no npm. Safe as a CI gate.
Exits non-zero on any failure.
"""
import json
import re
import sys

import subprocess

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
TPL = ARGS[0] if ARGS else "template.tpl"
METADATA = None
if "--metadata" in sys.argv:
    i = sys.argv.index("--metadata")
    METADATA = sys.argv[i + 1] if i + 1 < len(sys.argv) else "metadata.yaml"
    if METADATA in ARGS:
        ARGS.remove(METADATA)
        TPL = ARGS[0] if ARGS else "template.tpl"

# require()'d API -> permission publicId it needs (None = no permission needed).
REQUIRE_PERMISSION = {
    "injectScript": "inject_script",
    "callInWindow": "access_globals",
    "copyFromWindow": "access_globals",
    "setInWindow": "access_globals",
    "createQueue": "access_globals",
    "aliasInWindow": "access_globals",
    "logToConsole": "logging",
    "makeString": None,
    "makeNumber": None,
    "getType": None,
    "JSON": None,
    "templateStorage": None,
    "copyFromDataLayer": "read_data_layer",
    "localStorage": "access_local_storage",
}

# window API -> the access_globals operation(s) GTM asserts on each path
# argument, in argument order.
WINDOW_API_OPS = {
    "callInWindow": [("execute",)],
    "copyFromWindow": [("read",)],
    "setInWindow": [("write",)],
    "createQueue": [("read", "write")],
    "aliasInWindow": [("write",), ("read",)],
}

WINDOW_CALL_RE = re.compile(
    r"\b(callInWindow|copyFromWindow|setInWindow|createQueue|aliasInWindow)\s*\(([^)]*)\)"
)
STRING_ARG_RE = re.compile(r"\s*(['\"])([^'\"]*)\1\s*$")

GALLERY_CATEGORIES = {
    "ADVERTISING", "AFFILIATE_MARKETING", "ANALYTICS", "ATTRIBUTION", "CHAT",
    "CONVERSIONS", "DATA_WAREHOUSING", "EMAIL_MARKETING", "EXPERIMENTATION",
    "HEAT_MAP", "LEAD_GENERATION", "MARKETING", "PERSONALIZATION",
    "REMARKETING", "SALES", "SESSION_RECORDING", "SOCIAL", "SURVEY",
    "TAG_MANAGEMENT", "UTILITY",
}


def strip_js_comments(js):
    """Remove // and /* */ comments from JS, leaving string literals intact.

    The permission scans below must see only code: a commented-out
    callInWindow('x') must neither satisfy a grant nor justify one, and a URL
    in a comment must not count as the script URL. A plain regex would also
    cut the `//` inside 'https://...', so walk the text and track quotes.
    """
    out = []
    i, n = 0, len(js)
    quote = None
    while i < n:
        c = js[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(js[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"`":
            quote = c
            out.append(c)
            i += 1
            continue
        if js.startswith("//", i):
            j = js.find("\n", i)
            i = n if j == -1 else j
            continue
        if js.startswith("/*", i):
            j = js.find("*/", i + 2)
            i = n if j == -1 else j + 2
            out.append(" ")
            continue
        out.append(c)
        i += 1
    return "".join(out)


SECTION_ORDER = [
    "TERMS_OF_SERVICE", "INFO", "TEMPLATE_PARAMETERS",
    "SANDBOXED_JS_FOR_WEB_TEMPLATE", "WEB_PERMISSIONS", "TESTS", "NOTES",
]
MARKER_RE = re.compile(r"^___([A-Z_]+)___$", flags=re.M)
PLAIN_START_BAD = set("-?:,[]{}#&*!|>'\"%@`")


def check_file_format(content):
    """The shape of the file itself (item 7 in the module docstring)."""
    failures = []
    if not content.startswith("\ufeff___TERMS_OF_SERVICE___"):
        failures.append("template.tpl must start with the UTF-8 byte order mark and ___TERMS_OF_SERVICE___")
    if "\r" in content:
        failures.append("template.tpl contains carriage returns (CRLF); the editor writes LF only")
    body = content.replace("\ufeff", "", 1)
    found = [m.group(1) for m in MARKER_RE.finditer(body)]
    if found != SECTION_ORDER:
        failures.append(f"section markers are {found}; the template editor writes exactly {SECTION_ORDER}, once each, in that order")
        return failures
    for m in MARKER_RE.finditer(body):
        before = body[max(0, m.start() - 4):m.start()]
        after = body[m.end():m.end() + 3]
        if m.start() and not (before.endswith("\n\n\n") and not before.startswith("\n\n\n\n")):
            failures.append(f"___{m.group(1)}___ must follow its section after exactly two blank lines (as the editor exports it)")
        if not (after.startswith("\n\n") and not after.startswith("\n\n\n")):
            failures.append(f"___{m.group(1)}___ must be followed by exactly one blank line (as the editor exports it)")
    if not body.endswith("\n\n\n") or body.endswith("\n\n\n\n"):
        failures.append("template.tpl must end with the three line breaks the editor writes after ___NOTES___")
    return failures


def check_tests_yaml(tests):
    """___TESTS___ must be the YAML the editor writes: `scenarios:`, then per
    scenario `- name: <scalar>` and `  code: |-` plus an indented block, then
    `setup: ...`. Standard library only; PyYAML, when installed, parses it too."""
    failures = []
    in_block = False
    names = 0
    codes = 0
    for n, line in enumerate(tests.split("\n"), 1):
        if in_block:
            if line == "" or line.startswith("    "):
                continue
            in_block = False
        if line in ("", "scenarios:") or re.match(r"^setup: ", line):
            continue
        if line == "  code: |-":
            in_block = True
            codes += 1
            continue
        m = re.match(r"^- name: (.+)$", line)
        if not m:
            failures.append(f"___TESTS___ line {n} is not `scenarios:`, `- name: ...`, `  code: |-`, a code line or `setup:`: {line[:70]!r}")
            continue
        names += 1
        v = m.group(1)
        if v[0] == "'":
            ok = re.fullmatch(r"'(?:[^']|'')*'", v) is not None
        elif v[0] == '"':
            ok = re.fullmatch(r'"(?:[^"\\]|\\.)*"', v) is not None
        else:
            ok = v[0] not in PLAIN_START_BAD and ": " not in v and " #" not in v and not v.endswith(":")
        if not ok:
            failures.append(
                f"___TESTS___ line {n}: scenario name is invalid YAML as written (quote it with single "
                f"quotes, doubling any '): {v[:70]!r}"
            )
    if names == 0 or names != codes:
        failures.append(f"___TESTS___ has {names} scenario name(s) and {codes} code block(s); each scenario needs both")
    try:
        import yaml  # optional: not part of the standard library
    except ImportError:
        yaml = None
    if yaml is not None:
        try:
            doc = yaml.safe_load(tests)
            scenarios = doc["scenarios"]
            bad = [s for s in scenarios if not (isinstance(s.get("name"), str) and isinstance(s.get("code"), str))]
            if bad:
                failures.append(f"___TESTS___ parses, but {len(bad)} scenario(s) lack a text name or code")
        except Exception as e:  # noqa: BLE001
            failures.append(f"___TESTS___ is not valid YAML: {str(e).splitlines()[0]}")
    return failures


def split_sections(content):
    parts = re.split(r"^___([A-Z_]+)___$", content, flags=re.M)
    sections = {}
    for i in range(1, len(parts), 2):
        sections[parts[i]] = parts[i + 1].strip()
    return sections


def validate(content, label):
    """Return a list of failures for one template's text (prints OK lines)."""
    failures = []
    sections = split_sections(content)

    # 0. the file's own shape and the ___TESTS___ YAML.
    fmt = check_file_format(content)
    failures += fmt
    if "TESTS" in sections:
        tf = check_tests_yaml(sections["TESTS"])
        failures += tf
        if not tf:
            print("OK   ___TESTS___ is the YAML the editor writes")
    if not fmt:
        print("OK   file format: byte order mark, LF, seven sections in editor order and spacing")

    # 1. JSON sections parse.
    json_sections = {}
    for name in ("INFO", "TEMPLATE_PARAMETERS", "WEB_PERMISSIONS"):
        if name not in sections:
            failures.append(f"missing section ___{name}___")
            continue
        try:
            json_sections[name] = json.loads(sections[name])
            print(f"OK   JSON parse: {name}")
        except Exception as e:  # noqa: BLE001
            failures.append(f"___{name}___ is not valid JSON: {e}")

    # Every scan below (window paths, require()s, script URLs) reads code only.
    js = strip_js_comments(sections.get("SANDBOXED_JS_FOR_WEB_TEMPLATE", ""))

    granted_perms = set()
    granted_globals = {"read": set(), "write": set(), "execute": set()}
    granted_urls = []
    logging_envs = []
    granted_layer_keys = []
    granted_layer_any = False
    granted_storage = {"read": set(), "write": set()}
    if "WEB_PERMISSIONS" in json_sections:
        for grant in json_sections["WEB_PERMISSIONS"]:
            pub = grant["instance"]["key"]["publicId"]
            granted_perms.add(pub)
            for p in grant["instance"].get("param", []):
                if pub == "inject_script" and p.get("key") == "urls":
                    granted_urls += [li.get("string") for li in p["value"].get("listItem", [])]
                if pub == "logging" and p.get("key") == "environments":
                    logging_envs.append(p["value"].get("string"))
            if pub == "read_data_layer":
                for p in grant["instance"].get("param", []):
                    if p.get("key") == "allowedKeys" and p["value"].get("string") == "any":
                        granted_layer_any = True
                    if p.get("key") == "keyPatterns":
                        granted_layer_keys += [li.get("string") for li in p["value"].get("listItem", [])]
            if pub == "access_local_storage":
                for p in grant["instance"].get("param", []):
                    if p.get("key") != "keys":
                        continue
                    for li in p["value"].get("listItem", []):
                        mk = [k["string"] for k in li["mapKey"]]
                        row = dict(zip(mk, [v.get("string", v.get("boolean")) for v in li["mapValue"]]))
                        for op in ("read", "write"):
                            if row.get(op) is True and "key" in row:
                                granted_storage[op].add(row["key"])
            if pub == "access_globals":
                for p in grant["instance"].get("param", []):
                    if p.get("key") != "keys":
                        continue
                    for li in p["value"].get("listItem", []):
                        mk = [k["string"] for k in li["mapKey"]]
                        mv = li["mapValue"]
                        row = dict(zip(mk, [v.get("string", v.get("boolean")) for v in mv]))
                        if "key" not in row:
                            continue
                        for op in ("read", "write", "execute"):
                            if row.get(op) is True:
                                granted_globals[op].add(row["key"])

    # 2. every window-API path granted EXACTLY, with the operation it needs.
    used_globals = {"read": set(), "write": set(), "execute": set()}
    for api, raw_args in WINDOW_CALL_RE.findall(js):
        args = raw_args.split(",")
        for idx, ops in enumerate(WINDOW_API_OPS[api]):
            m = STRING_ARG_RE.match(args[idx]) if idx < len(args) else None
            if not m:
                failures.append(
                    f"{api}(...) argument {idx + 1} is not a string literal; "
                    "its access_globals grant cannot be verified"
                )
                continue
            path = m.group(2)
            for op in ops:
                used_globals[op].add(path)
            missing = [op for op in ops if path not in granted_globals[op]]
            if missing:
                have = sorted(k for op in ops for k in granted_globals[op])
                failures.append(
                    f"{api}('{path}') needs access_globals {'+'.join(ops)} on the exact key "
                    f"'{path}' (GTM matches the full dotted path); granted for "
                    f"{'+'.join(ops)}: {have or 'nothing'}"
                )
            else:
                print(f"OK   {api}('{path}') -> access_globals {'+'.join(ops)} on '{path}' granted")

    # 2b. data layer reads and local storage keys: exact literal keys, no more, no less.
    used_layer = set()
    for raw_args in re.findall(r"\bcopyFromDataLayer\s*\(([^)]*)\)", js):
        m = STRING_ARG_RE.match(raw_args.split(",")[0])
        if not m:
            failures.append("copyFromDataLayer(...) argument 1 is not a string literal; its read_data_layer grant cannot be verified")
            continue
        used_layer.add(m.group(2))
        if not granted_layer_any and m.group(2) not in granted_layer_keys:
            failures.append(f"copyFromDataLayer('{m.group(2)}') needs read_data_layer on the exact key; granted: {sorted(granted_layer_keys) or 'nothing'}")
    if "read_data_layer" in granted_perms and not granted_layer_any and set(granted_layer_keys) != used_layer:
        failures.append(f"read_data_layer keys {sorted(granted_layer_keys)} must equal the literal keys copyFromDataLayer reads {sorted(used_layer)}")
    if granted_layer_any:
        failures.append("read_data_layer must not allow ANY key (least privilege): list the keys")
    used_storage = {"read": set(), "write": set()}
    for method, raw_args in re.findall(r"\blocalStorage\.(getItem|setItem|removeItem)\s*\(([^)]*)\)", js):
        m = STRING_ARG_RE.match(raw_args.split(",")[0])
        if not m:
            failures.append(f"localStorage.{method}(...) argument 1 is not a string literal; its access_local_storage grant cannot be verified")
            continue
        op = "read" if method == "getItem" else "write"
        used_storage[op].add(m.group(2))
        if m.group(2) not in granted_storage[op]:
            failures.append(f"localStorage.{method}('{m.group(2)}') needs access_local_storage {op} on that key")
    if "access_local_storage" in granted_perms:
        for op in ("read", "write"):
            if granted_storage[op] != used_storage[op]:
                failures.append(f"access_local_storage {op} keys {sorted(granted_storage[op])} must equal the literal keys the JS uses {sorted(used_storage[op])}")

    # 3. require()'d APIs have their permission.
    needed_perms = set()
    for api in re.findall(r"require\(['\"]([^'\"]+)['\"]\)", js):
        need = REQUIRE_PERMISSION.get(api, "__UNKNOWN__")
        if need not in (None, "__UNKNOWN__"):
            needed_perms.add(need)
        if need == "__UNKNOWN__":
            failures.append(
                f"require('{api}') is not in the known-API permission map; "
                "extend REQUIRE_PERMISSION in this script"
            )
        elif need is None:
            print(f"OK   require('{api}') needs no permission")
        elif need in granted_perms:
            print(f"OK   require('{api}') -> permission '{need}' granted")
        else:
            failures.append(f"require('{api}') needs permission '{need}' which is not granted")

    # 4. Gallery categories.
    cats = json_sections.get("INFO", {}).get("categories")
    if not isinstance(cats, list) or not 1 <= len(cats) <= 3:
        failures.append("___INFO___.categories must be a list of 1-3 Gallery categories")
    else:
        bad = [c for c in cats if c not in GALLERY_CATEGORIES]
        if bad:
            failures.append(f"___INFO___.categories has unsupported values: {bad}")
        else:
            print(f"OK   Gallery categories: {cats}")

    # 5. least privilege: nothing granted beyond what the JS uses.
    unneeded = sorted(granted_perms - needed_perms)
    if unneeded:
        failures.append(f"permission(s) granted that no require()'d API needs: {unneeded}")
    for op in ("read", "write", "execute"):
        extra = sorted(granted_globals[op] - used_globals[op])
        if extra:
            failures.append(
                f"access_globals grants {op} on {extra}, which the sandboxed JS never uses "
                f"with {op} (grants must equal the literal paths used)"
            )
    if "inject_script" in granted_perms or granted_urls:
        wild = [u for u in granted_urls if u is None or "*" in u]
        if wild:
            failures.append(f"inject_script grants wildcard/non-literal URL(s): {wild}")
        literal_urls = {m[1] for m in re.findall(r"(['\"])(https?://[^'\"]*)\1", js)}
        if set(u for u in granted_urls if u) != literal_urls:
            failures.append(
                f"inject_script URLs {sorted(u for u in granted_urls if u)} must equal the literal "
                f"script URL(s) in the JS {sorted(literal_urls)}"
            )
        elif not wild:
            print(f"OK   inject_script URLs equal the JS literal(s): {sorted(literal_urls)}")
    if "logging" in granted_perms:
        if logging_envs != ["debug"]:
            failures.append(f"logging environments must be exactly 'debug', got {logging_envs}")
        else:
            print("OK   logging environments: debug only")
    if not failures:
        print("OK   least privilege: no grant beyond what the sandboxed JS uses")

    return [f"[{label}] {f_}" for f_ in failures]


def git(*args):
    return subprocess.run(["git", *args], capture_output=True)


def gallery_sha(metadata_path):
    with open(metadata_path) as f:
        text = f.read()
    shas = re.findall(r"^\s*-\s*sha:\s*['\"]?([0-9a-f]{40})['\"]?\s*$", text, flags=re.M)
    return shas


def check_metadata(metadata_path, head_content):
    failures = []
    shas = gallery_sha(metadata_path)
    if not shas:
        return [f"{metadata_path} has no 40-hex `- sha:` entries under versions"]
    for sha in shas:
        if git("cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            failures.append(f"{metadata_path} lists {sha}, which is not a commit in this clone "
                            "(fetch full history: actions/checkout fetch-depth: 0)")
    served = shas[0]
    if failures:
        return failures
    if git("merge-base", "--is-ancestor", served, "HEAD").returncode != 0:
        failures.append(
            f"Gallery-served sha {served} (first entry in {metadata_path}) is not an ancestor of "
            "HEAD. Merge template PRs with a MERGE COMMIT: squash/rebase rewrite the sha "
            "metadata.yaml points at."
        )
    shown = git("show", f"{served}:template.tpl")
    if shown.returncode != 0:
        failures.append(f"{served} has no template.tpl")
        return failures
    served_content = shown.stdout.decode("utf-8")
    if served_content != head_content:
        failures.append(
            f"template.tpl differs from the version the Gallery serves ({served}). Commit the "
            "template change, then add its sha as the FIRST entry of metadata.yaml versions "
            "in a follow-up commit on the same branch."
        )
    else:
        print(f"OK   Gallery-served sha {served} carries this exact template.tpl")
    failures += validate(served_content, f"gallery {served[:8]}")
    return failures


def main():
    with open(TPL, encoding="utf-8") as f:
        content = f.read()
    failures = validate(content, TPL)
    if METADATA:
        failures += check_metadata(METADATA, content)

    if failures:
        print("\nFAILURES:")
        for f_ in failures:
            print(f"  - {f_}")
        return 1
    print("\nAll template validity checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
