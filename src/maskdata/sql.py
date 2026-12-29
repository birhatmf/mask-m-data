"""SQL dökümü (PostgreSQL, MySQL, SQL Server, SQLite). Yalnızca değerler değişir, komutlar ve tablo yapısı aynen kalır."""
from __future__ import annotations

import re
from pathlib import Path

from .labels import STRUCT, db_role
from .model import Doc, MaskError, Span, fold
from .office import decode, group, masked

_NAME = r'(?:"[^"\n]+"|`[^`\n]+`|\[[^\]\n]+\]|[\w$]+)'
_TABLE = rf"{_NAME}(?:\s*\.\s*{_NAME})*"
_TOKEN = re.compile(r"""
    (?P<skip>/\*!\d*|\s+)
  | (?P<comment>--[^\n]*|/\*.*?\*/)
  | (?P<string>(?P<prefix>\b(?:[NEBXnebx]|_\w+\s*))?')
  | (?P<quoted>"(?:[^"]|"")*"|`[^`]*`)
  | (?P<dollar>\$(?:[^\W\d]\w*)?\$)
  | (?P<number>(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.]))
  | (?P<word>[\w$@\#]+)
  | (?P<other>.)
""", re.X | re.S)
_INSERT = re.compile(rf"(?:INSERT|REPLACE)\s+(?:(?:LOW_PRIORITY|DELAYED|HIGH_PRIORITY|IGNORE|OR\s+\w+)\s+)*(?:INTO\s+)?(?P<table>{_TABLE})\s*(?:\((?P<cols>[^()]*)\)\s*)?(?:OVERRIDING\s+\w+\s+VALUE\s+)?VALUES?\b", re.I)
_CREATE = re.compile(rf"CREATE\s+(?:\w+\s+){{0,3}}?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<table>{_TABLE})\s*\(", re.I)
_COPY = re.compile(rf"COPY\s+(?P<table>{_TABLE})\s*(?:\((?P<cols>[^()]*)\)\s*)?FROM\s+stdin\b(?P<how>[^;\n]*);[^\n]*\n", re.I)
_TYPE = re.compile(r"(?:[^,()\n;]|\((?:[^()']|'[^']*')*\))*")
_ENUM = re.compile(rf"CREATE\s+TYPE\s+(?P<name>{_TABLE})\s+AS\s+ENUM\b", re.I)
_REFERS = re.compile(rf"\bREFERENCES\s+(?P<table>{_TABLE})\s*\((?P<cols>[^()]*)\)", re.I)
_FOREIGN = re.compile(rf"(?P<head>ALTER\s+TABLE\s+(?:ONLY\s+|IF\s+EXISTS\s+)*|CREATE\s+(?:\w+\s+){{0,3}}?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)(?P<table>{_TABLE})|FOREIGN\s+KEY\s*(?:{_NAME}\s*)?\((?P<cols>[^()]*)\)\s*REFERENCES\s+(?P<other>{_TABLE})\s*\((?P<keys>[^()]*)\)", re.I)
_NOT_COLUMN = {"constraint", "primary", "key", "unique", "index", "foreign", "check", "fulltext", "spatial", "exclude", "like", "period"}
_BOILER = re.compile(r"--\s*(?:$|-+|Name:|Data for Name:|TOC entry|Dumped |PostgreSQL |MySQL dump|MariaDB dump|Server version|Table structure|Dumping |Current Database|Dump completed|Temporary|Final view)")
_PG_ESC = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_MY_ESC = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a"}


def _bare(name: str) -> str:
    last = re.findall(_NAME, name)[-1]
    return last[1:-1] if last[0] in '"`[' else last


class Sql:
    def __init__(self, path: Path, password: str = ""):
        data = path.read_bytes()
        if data[:5] == b"PGDMP":
            raise MaskError("Bu, pg_dump'ın ikili dökümü. Düz SQL olarak yeniden alın: pg_dump --format=plain")
        self.raw, self.encoding, self.errors = decode(data), "utf-8", "strict"
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            self.encoding = "utf-16"
        elif data[:3] == b"\xef\xbb\xbf":
            self.encoding = "utf-8-sig"
        else:
            for enc, err in (("utf-8", "strict"), ("utf-8", "surrogateescape") if re.search(rb"utf-?8", data[:8000], re.I) else ("cp1254", "strict"), ("latin-1", "strict")):
                try:
                    self.raw, self.encoding, self.errors = data.decode(enc, err), enc, err
                    break
                except UnicodeDecodeError:
                    continue
        self.mysql = bool(re.search(r"MySQL dump|MariaDB dump|\bENGINE\s*=|(?:INTO|TABLE|EXISTS)\s+`", self.raw))
        self.edits: list[tuple[int, int, str]] = []        # her hücrenin ham yeri ve yazım biçimi
        self.rows: list[list[tuple[str, str]]] = [[]]
        self.columns: dict[str, list[str]] = {}
        self.types: dict[str, str] = {}
        self.warnings: list[str] = []
        self._read()
        parts, named, self.cells, pos = [], [], [], 0
        for row in self.rows:
            for i, (value, name) in enumerate(row):
                if i:
                    parts.append("\t")
                    pos += 1
                self.cells.append((pos, pos + len(value), None, value))
                named.append((pos, pos + len(value), name))
                parts.append(value)
                pos += len(value)
            if row:
                parts.append("\n")
                pos += 1
        self.doc = Doc("".join(parts), warnings=self.warnings, cells=named, database=True)
        self._leftover()

    # ---------- okuma ----------
    def _cell(self, a: int, b: int, how: str, value: str, name: str) -> None:
        if value.strip():
            self.edits.append((a, b, how))
            self.rows[-1].append((value, name))

    def _string(self, start: int, quote: str, slash: bool) -> tuple[int, str]:
        """Açılış tırnağından sonrası: (kapanıştan sonraki yer, çözülmüş değer)."""
        raw = self.raw
        rx = re.compile(rf"[^{quote}\\]+|{quote}{quote}|\\." if slash else rf"[^{quote}]+|{quote}{quote}", re.S)
        out, pos = [], start
        while m := rx.match(raw, pos):
            t = m.group()
            out.append(quote if t == quote * 2 else (_MY_ESC if self.mysql else _PG_ESC).get(t[1], t[1]) if slash and t[0] == "\\" else t)
            pos = m.end()
        if pos >= len(raw):
            raise MaskError(f"SQL dosyası okunamadı: {raw.count(chr(10), 0, start) + 1}. satırda başlayan metin kapanmıyor. Çıktı oluşturulmadı.")
        return pos + 1, "".join(out)

    def _names(self, table: str, cols: str | None) -> tuple[str, list[str]]:
        table = _bare(table)
        return table, [_bare(c) for c in re.findall(_NAME, cols)] if cols else self.columns.get(table.lower(), [])

    def _read(self) -> None:
        raw, pos, end = self.raw, 0, len(self.raw)
        table, cols, depth, col, mode = "", [], 0, 0, ""       # mode: "" | "values" | "create"
        before, last, fresh, binary = "", "", False, False

        def name() -> str:
            if mode == "values" and depth:
                return f"{table}.{cols[col] if col < len(cols) else f'{col + 1}. sütun'}"
            if last == "=" and before and isinstance(db_role("", before), tuple):
                return before
            return STRUCT

        while pos < end:
            m = _TOKEN.match(raw, pos)
            kind, text, start, pos = m.lastgroup, m.group(), pos, m.end()
            if kind == "skip":
                continue
            if self.mysql and text[0] == "#":
                pos = raw.find("\n", start) if "\n" in raw[start:start + 100_000] else end
                self.rows.append([])
                self._cell(start + 1, pos, "comment", raw[start + 1:pos], STRUCT)
                continue
            if kind == "comment":
                if not _BOILER.match(text):
                    tail = 2 if text[0] == "/" else 0
                    if mode != "values":
                        self.rows.append([])
                    self._cell(start + 2, pos - tail, "comment", raw[start + 2:pos - tail], STRUCT)
                continue
            if kind == "string" or text[0] == '"' and (self.mysql or mode == "values"):
                quote = "'" if kind == "string" else '"'
                prefix = (m["prefix"] or "").strip().upper()
                slash = self.mysql or prefix == "E"
                if kind != "string":
                    pos = start + 1
                body = pos
                pos, value = self._string(pos, quote, slash)
                if prefix in ("B", "X", "_BINARY"):
                    binary = True
                else:
                    self._cell(body, pos - 1, ("slash" if slash else "plain") + quote, value, name())
                last = "string"
                continue
            if kind == "dollar" and mode == "values" and depth:
                close = raw.find(text, pos)
                if close < 0:
                    raise MaskError("SQL dosyası okunamadı: $$ ile başlayan metin kapanmıyor. Çıktı oluşturulmadı.")
                self._cell(pos, close, "raw", raw[pos:close], name())
                pos = close + len(text)
                continue
            if kind == "number":
                if mode == "values" and depth or last == "=":
                    self._cell(start, pos, "number", text, name())
                last = "number"
                continue
            if kind in ("word", "quoted"):
                up = text.upper()
                if kind == "word" and text[:2] in ("0x", "0X"):
                    binary = True
                if mode == "values" and not depth:
                    mode = ""
                if kind == "word" and not (mode == "values" and depth):
                    if up in ("INSERT", "REPLACE") and (got := _INSERT.match(raw, start)):
                        table, cols = self._names(got["table"], got["cols"])
                        mode, depth, col, pos = "values", 0, 0, got.end()
                    elif up == "CREATE" and (got := _CREATE.match(raw, start)):
                        table = _bare(got["table"])
                        cols = self.columns[table.lower()] = []
                        mode, depth, fresh, pos = "create", 1, True, got.end()
                        self.rows.append([])
                        continue
                    elif up == "COPY" and (got := _COPY.match(raw, start)):
                        pos = self._copy(got)
                    elif mode == "create" and depth == 1 and fresh and text.lower() not in _NOT_COLUMN:
                        cols.append(text)
                        self.types[fold(f"{table}.{text}")] = _TYPE.match(raw, pos).group()
                elif kind == "quoted" and mode == "create" and depth == 1 and fresh:
                    cols.append(_bare(text))
                    self.types[fold(f"{table}.{_bare(text)}")] = _TYPE.match(raw, pos).group()
                fresh = False
                before, last = _bare(text) if kind == "quoted" else text, "word"
                continue
            if text == "[" and mode in ("create", "") and (got := re.compile(r"\[([^\]\n']+)\]").match(raw, start)):
                if mode == "create" and depth == 1 and fresh:
                    cols.append(got[1])
                    self.types[fold(f"{table}.{got[1]}")] = _TYPE.match(raw, got.end()).group()
                fresh, before, last, pos = False, got[1], "word", got.end()
                continue
            if mode and text == "(":
                depth += 1
                if mode == "values" and depth == 1:
                    col = 0
                    self.rows.append([])
            elif mode and text == ")":
                depth -= 1
                if mode == "create" and depth <= 0:
                    mode = ""
            elif mode and text == "," and depth == 1:
                col, fresh = col + 1, True
            elif text == ";" and not depth:
                mode, before = "", ""
            last = text
        if mode == "values" and depth:
            raise MaskError("SQL dosyası yarıda kesilmiş görünüyor. Çıktı oluşturulmadı.")
        if binary:
            self.warnings.append("Dosyada ikili (binary) veri var. İçi taranmadı ve aynen kaldı.")

    def _copy(self, head) -> int:
        """COPY ... FROM stdin: sekmeyle ayrılmış satırlar, "\\." ile biter."""
        if re.search(r"csv|binary|delimiter|null", head["how"], re.I):
            raise MaskError("Bu COPY biçimi desteklenmiyor. Dökümü pg_dump'ın varsayılan ayarlarıyla ya da --inserts ile alın.")
        raw, pos = self.raw, head.end()
        table, cols = self._names(head["table"], head["cols"])
        while True:
            stop = raw.find("\n", pos)
            line = raw[pos:stop if stop >= 0 else len(raw)].rstrip("\r")
            if line == "\\.":
                return pos + len(line)
            if stop < 0:
                raise MaskError("SQL dosyası yarıda kesilmiş görünüyor: COPY bölümü bitmiyor. Çıktı oluşturulmadı.")
            self.rows.append([])
            at = pos
            for i, field in enumerate(line.split("\t")):
                if field != "\\N":
                    value = re.sub(r"\\(.)", lambda m: _PG_ESC.get(m[1], m[1]), field) if "\\" in field else field
                    self._cell(at, at + len(field), "copy", value, f"{table}.{cols[i] if i < len(cols) else f'{i + 1}. sütun'}")
                at += len(field) + 1
            pos = stop + 1

    def _leftover(self) -> None:
        """Hücre sayılmayan bölümde açık kişisel veri kaldıysa haber verir."""
        from . import rules

        parts, pos = [], 0
        for a, b, _ in self.edits:
            parts.append(self.raw[pos:a])
            pos = b
        rest = " ".join(parts) + self.raw[pos:]
        self._schema(rest)
        if rules.EMAIL.search(rest) or any(rules.valid_tckn(m.group()) for m in re.finditer(r"(?<!\w)[1-9]\d{10}(?!\w)", rest)):
            self.warnings.append("SQL komutlarının içinde (tırnak dışında) kişisel veri olabilir. Bu bölüm değiştirilmedi, gözle kontrol edin.")

    def _schema(self, rest: str) -> None:
        """ENUM sütunlarını ve tablolar arası bağları yapıdan okur; veri satırlarına bakmaz."""
        enums = {fold(_bare(m["name"])) for m in _ENUM.finditer(rest)}
        for name, kind in self.types.items():
            if not kind.strip():
                continue
            first = re.match(rf"\s*({_TABLE})", kind)
            word = fold(_bare(first[1])) if first else ""
            if word in enums or word in ("enum", "bool", "boolean", "bit"):
                self.doc.fixed.add(name)
            if ref := _REFERS.search(kind):
                self.doc.links[name] = fold(f"{_bare(ref['table'])}.{_bare(ref['cols'])}")
        table = ""
        for m in _FOREIGN.finditer(rest):
            if m["head"]:
                table = _bare(m["table"])
                continue
            for a, b in zip(re.findall(_NAME, m["cols"]), re.findall(_NAME, m["keys"])):
                self.doc.links[fold(f"{table}.{_bare(a)}")] = fold(f"{_bare(m['other'])}.{_bare(b)}")

    # ---------- yazma ----------
    def _write(self, how: str, value: str) -> str:
        if how == "number":
            return value if re.fullmatch(r"-?\d+(?:\.\d+)?", value) else "'" + value.replace("'", "''") + "'"
        if how == "copy":
            for a, b in (("\\", "\\\\"), ("\t", "\\t"), ("\n", "\\n"), ("\r", "\\r"), ("\b", "\\b"), ("\f", "\\f"), ("\v", "\\v")):
                value = value.replace(a, b)
            return value
        if how in ("raw", "comment"):
            return value
        if how.startswith("slash"):
            value = value.replace("\\", "\\\\").replace("\0", "\\0").replace("\n", "\\n").replace("\r", "\\r").replace("\x1a", "\\Z" if self.mysql else "\x1a")
        return value.replace(how[-1], how[-1] * 2)

    def save(self, out: Path, spans: list[Span], labels: bool, fake=None) -> None:
        """SQL'de etiket yazılmaz: "[Hasta 1]" TCKN ya da sayı sütununa sığmaz, dosya yüklenmez."""
        if fake is None:
            from .fake import Faker
            fake = Faker()
        parts, pos = [], 0
        for i, mine in group(self.cells, spans):
            a, b, how = self.edits[i]
            start, end, _, value = self.cells[i]
            parts += [self.raw[pos:a], self._write(how, masked(value, start, end, mine, labels, fake, self.doc.cells[i][2]))]
            pos = b
        text = "".join(parts) + self.raw[pos:]
        try:
            out.write_bytes(text.encode(self.encoding, self.errors))
        except UnicodeEncodeError as exc:
            raise MaskError("Dosyanın karakter kodlaması Türkçe harfleri taşımıyor. Dökümü UTF-8 olarak yeniden alın.") from exc
