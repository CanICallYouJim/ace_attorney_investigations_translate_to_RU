"""Собрать дерево ветки `main` — то, что видит и скачивает игрок.

Ветка `main` не пишется руками: она **генерируется** из этого репозитория, как
gh-pages. Иначе витрина неминуемо разойдётся с кодом — README будет обещать одно,
а патчер делать другое.

Что складывается:

    <out>/patcher/*.py        точка входа и модули tools/, от которых она зависит
    <out>/patcher/data/       данные перевода, урезанные до нужных полей
    <out>/patcher/data/graphics_layers/   слой русских надписей: только наши пиксели
    <out>/patcher/requirements.txt

Список модулей не выписан руками, а вычисляется: разбираем импорты `aai2ru.py`
и идём по ним вглубь. Забыть модуль поэтому нельзя, а лишний не попадёт.

Данные режутся до того, что читает сборка: непереведённые сегменты патчеру
не нужны вовсе (`build.py` смотрит только на заполненное `ru`), а служебные поля
не нужны тем более. 6,3 МБ превращаются примерно в 2,5.

    python tools/publish_release.py                  # собрать дерево
    python tools/publish_release.py --exe            # плюс собрать AAI2-RU.exe
    python tools/publish_release.py --exe --fast     # обновить только .py и пересобрать .exe по кешу
    python tools/publish_release.py --exe --clean    # полная чистая пересборка без кеша
    python tools/publish_release.py --out D:/release
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from common import CASES, DOCS, PROJECT, WORK, case_json, load_json, save_json

PATCHER = PROJECT / "patcher"
SHOWCASE = PROJECT / "release"     # исходник витрины: README, лицензия, кадры
TOOLS = PROJECT / "tools"
DEFAULT_OUT = PROJECT / "dist" / "release"
ENTRY = "aai2ru"
EXE_NAME = "AAI2-RU"

# Пакеты, без которых патчер не соберёт бандлы. Версии фиксируются те, на которых
# всё проверено: UnityPy меняет внутренности от версии к версии.
REQUIREMENTS = """\
# Зависимости патчера. Ставятся только тем, кто запускает его скриптом,
# а не .exe: в .exe они уже внутри.
#
#     pip install -r requirements.txt
#     python aai2ru.py
#
UnityPy=={unitypy}
fonttools=={fonttools}
"""


def module_closure(entry: str) -> list[Path]:
    """Все локальные модули, до которых дотягивается точка входа."""
    search = [PATCHER, TOOLS]
    found: dict[str, Path] = {}
    queue = [entry]
    while queue:
        name = queue.pop()
        if name in found:
            continue
        path = next((d / f"{name}.py" for d in search if (d / f"{name}.py").exists()), None)
        if path is None:
            continue                    # сторонний пакет — не наша забота
        found[name] = path
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                queue += [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                queue.append(node.module.split(".")[0])
    return [found[k] for k in sorted(found)]


def slim_entries() -> tuple[dict, dict]:
    """Переводы реплик, урезанные до полей, которые читает сборка."""
    keep = ("file", "block", "index", "en", "ru")
    out: dict[int, list[dict]] = {}
    total = done = 0
    for case in CASES:
        data = load_json(case_json(case))
        if not data:
            continue
        total += len(data["entries"])
        rows = [{k: e[k] for k in keep} for e in data["entries"] if e.get("ru")]
        done += len(rows)
        out[case] = rows
    return out, {"segments_total": total, "segments_done": done}


def slim_strings() -> tuple[dict, dict]:
    """Переводы строковых таблиц — только записи с русским."""
    data = load_json(WORK / "strings.json")
    tables = {}
    total = done = 0
    for name, rows in data["tables"].items():
        total += len(rows)
        kept = {key: {"ru": row["ru"]} for key, row in rows.items() if row.get("ru")}
        done += len(kept)
        if kept:
            tables[name] = kept
    return {"source": data.get("source"), "tables": tables}, \
           {"strings_total": total, "strings_done": done}


def copy_if_changed(src: Path, dst: Path) -> bool:
    """Копировать файл только если содержимое или время изменились."""
    if dst.exists():
        s, d = src.stat(), dst.stat()
        if s.st_size == d.st_size and (s.st_mtime_ns == d.st_mtime_ns or src.read_bytes() == dst.read_bytes()):
            return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def sync_json(path: Path, data: object) -> bool:
    """Записать JSON только при изменении содержимого, сохраняя mtime неизменным."""
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if path.exists() and path.read_bytes() == raw:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return True


def copy_layers(dest: Path) -> int:
    """Слой русских надписей — в данные патчера. Устаревший слой не везём.

    Полных игровых картинок в слое нет. Маленькая иконка установщика копируется
    отдельно по поручению пользователя. Здесь едет только слой — наши пиксели и рецепты, — и склеивается
    у игрока из его же текстуры (`picture_layer.py`). Листы для показа
    остаются дома: это кадры игры.
    """
    from layer_localized import stale
    from picture_layer import FOLDER

    problems = stale()
    if problems:
        raise SystemExit("слой русских надписей в выпуск не годится:\n  " + "\n  ".join(problems))
    manifest = load_json(FOLDER / "manifest.json")
    if not manifest or not manifest["pictures"]:
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    sync_json(dest / "manifest.json", manifest)
    expected = {dest / "manifest.json"}
    for entry in manifest["pictures"]:
        for rel in (entry.get("layer"), entry.get("mask")):
            if rel:
                target = dest / rel
                expected.add(target)
                copy_if_changed(FOLDER / rel, target)
    for existing in list(dest.rglob("*")):
        if existing.is_file() and existing not in expected:
            existing.unlink()
    size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
    print(f"слой русских надписей: картинок {len(manifest['pictures'])}, {size / 1024:.0f} КБ")
    return len(manifest["pictures"])


def graphics_progress(families: dict, manifest: dict, policy: dict) -> dict:
    """GK2 only; unclassified localized textures remain in the denominator.

    A shipped layer is the evidence of completion. An accepted local PNG which
    cannot be distributed is still pending for readers of the public README.
    """
    source = {v["base"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
              for v in families.values()
              if v["bundle"].startswith("gk2_") and v["type"] == "Texture2D"}
    source |= set(policy["gk2_interface"])
    excluded = set(policy["excluded"])
    unknown = excluded - source
    if unknown:
        raise ValueError(f"graphics exclusions missing from source: {sorted(unknown)}")
    materials = set(policy.get("material_textures", {}))
    model_shipped = {e["name"] for e in manifest["pictures"] if e.get("kind") == "material"}
    unknown_models = model_shipped - materials
    if unknown_models:
        raise ValueError(f"shipped material textures missing from inventory: {sorted(unknown_models)}")
    shipped = {e["name"] for e in manifest["pictures"] if e.get("kind") != "material"}
    unknown = shipped - source - set(policy["outside_gk2"])
    if unknown:
        raise ValueError(f"shipped pictures missing from GK2 inventory: {sorted(unknown)}")
    if shipped & excluded:
        raise ValueError(f"translated pictures classified as excluded: {sorted(shipped & excluded)}")
    required = source - excluded
    if not required:
        raise ValueError("empty GK2 picture inventory")
    done = len(shipped & required)
    total = len(required)
    stats = {"gk2_pictures_done": done, "gk2_pictures_total": total,
             "gk2_pictures_percent": f"{100 * done / total:.1f}".replace(".", ",")}
    if materials:
        stats.update(gk2_materials_done=len(model_shipped), gk2_materials_total=len(materials))
    return stats


def content_fingerprint(data_out: Path) -> str:
    """Short SHA-256 of shipped translation payloads (scripts, strings, graphics manifest)."""
    h = hashlib.sha256()
    parts = [
        "common.json", "case1.json", "case2.json", "case3.json",
        "case4.json", "case5.json", "strings.json", "graphics_layers/manifest.json",
    ]
    for rel in parts:
        path = data_out / rel
        if path.is_file():
            h.update(rel.encode("utf-8") + b"\0")
            h.update(path.read_bytes())
    return h.hexdigest()[:16]


def write_graphics_bar(out: Path, stats: dict) -> None:
    done, total = stats["gk2_pictures_done"], stats["gk2_pictures_total"]
    label = f"Картинки GK2: {done} из {total} ({stats['gk2_pictures_percent']}%)"
    width = 600 * done / total
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="48" '
           f'viewBox="0 0 600 48" role="img" aria-labelledby="title">\n'
           f'  <title id="title">{label}</title>\n'
           '  <rect width="600" height="48" rx="6" fill="#172554"/>\n'
           f'  <text x="14" y="25" fill="white" font-family="sans-serif" '
           f'font-size="16">{label}</text>\n'
           '  <rect y="38" width="600" height="10" fill="#334155"/>\n'
           f'  <rect y="38" width="{width:.2f}" height="10" fill="#22c55e"/>\n'
           '</svg>\n')
    (out / "graphics-progress.svg").write_text(svg, encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="куда собирать")
    ap.add_argument("--exe", action="store_true", help="собрать ещё и .exe через PyInstaller")
    ap.add_argument("--fast", action="store_true",
                    help="обновить только код патчера, оставив уже собранные данные и графику")
    ap.add_argument("--clean", action="store_true",
                    help="очистить дерево и кеш PyInstaller перед сборкой")
    ap.add_argument("--tag", help="тег выпуска, например v2026-11-27.1")
    ap.add_argument("--vt", action="store_true",
                    help="после сборки .exe отправить его на VirusTotal (нужен VT_API_KEY)")
    args = ap.parse_args()

    sys.path.insert(0, str(PATCHER))
    from launcher_update import version
    built = time.strftime("%Y-%m-%d")
    tag = args.tag or f"v{built}"
    if version(tag) is None:
        ap.error("--tag: ожидается vГГГГ-ММ-ДД или vГГГГ-ММ-ДД.N")

    out = args.out
    patcher_out = out / "patcher"
    if args.clean and patcher_out.exists():
        shutil.rmtree(patcher_out)
    data_out = patcher_out / "data"
    data_out.mkdir(parents=True, exist_ok=True)

    modules = module_closure(ENTRY)
    wanted_py = {path.name for path in modules}
    for stale_py in patcher_out.glob("*.py"):
        if stale_py.name not in wanted_py:
            stale_py.unlink()
    updated = [path for path in modules if copy_if_changed(path, patcher_out / path.name)]
    print(f"модулей: {len(modules)} (обновлено: {len(updated)})")
    for path in updated:
        print(f"   {path.parent.name}/{path.name}")

    # Таблица опкодов — не документация, а данные разбора: без неё tps.py
    # не прочитает ни одной реплики. Ложится рядом с модулями, там её и ищет.
    copy_if_changed(DOCS / "opcodes.json", patcher_out / "opcodes.json")
    for name in ("ig-logo.png", "ig-animation.png"):
        copy_if_changed(PATCHER / "assets" / name, patcher_out / "assets" / name)

    fast_ready = (args.fast and not args.clean
                  and (data_out / "version.json").exists()
                  and (patcher_out / "assets" / "installer.ico").exists())
    if fast_ready:
        stats = load_json(data_out / "version.json")
        changed = False
        if args.tag and stats.get("tag") != tag:
            stats["tag"] = tag
            changed = True
        fp = content_fingerprint(data_out)
        if stats.get("content_sha") != fp:
            stats["content_sha"] = fp
            changed = True
        if changed:
            sync_json(data_out / "version.json", stats)
        write_showcase(out, stats)
        print("данные и графика: без изменений (--fast)")
    else:
        from build_installer_icon import build as build_icon
        build_icon()
        (patcher_out / "assets").mkdir(exist_ok=True)
        for name in ("installer.ico", "installer.png", "installer.json"):
            copy_if_changed(PATCHER / "assets" / name, patcher_out / "assets" / name)

        entries, stats = slim_entries()
        for case, rows in entries.items():
            name = "common.json" if case == 0 else f"case{case}.json"
            sync_json(data_out / name, {"case": case, "entries": rows})
        strings, more = slim_strings()
        sync_json(data_out / "strings.json", strings)
        stats |= more
        stats["pictures_done"] = copy_layers(data_out / "graphics_layers")
        stats |= graphics_progress(
            load_json(WORK / "localized_assets.json")["families"],
            load_json(data_out / "graphics_layers" / "manifest.json"),
            load_json(WORK / "graphics_ru" / "coverage.json"))

        stats |= {
            "built": built,
            "tag": tag,
            "content_sha": content_fingerprint(data_out),
            "unitypy": version_of("UnityPy"),
            "fonttools": version_of("fonttools"),
        }
        sync_json(data_out / "version.json", stats)
        req_text = REQUIREMENTS.format(unitypy=stats["unitypy"], fonttools=stats["fonttools"])
        req_path = patcher_out / "requirements.txt"
        if not req_path.exists() or req_path.read_text(encoding="utf-8") != req_text:
            req_path.write_text(req_text, encoding="utf-8")

        write_showcase(out, stats)
        write_graphics_bar(out, stats)

    size = sum(p.stat().st_size for p in patcher_out.rglob("*") if p.is_file())
    print(f"\nреплик:  {stats['segments_done']} из {stats['segments_total']}")
    print(f"таблицы: {stats['strings_done']} из {stats['strings_total']}")
    print(f"дерево:  {out}  ({size / 2**20:.1f} МБ)")

    if args.exe:
        code = build_exe(patcher_out, out, clean=args.clean)
        if code == 0:
            # An old executable may have filled exe_mb before this rebuild.
            # Render again using the size of the executable actually published.
            write_showcase(out, stats)
            if args.vt:
                from virustotal import get_api_key, scan_file

                api_key = get_api_key()
                if not api_key:
                    print("\n! --vt пропущен: не задан VT_API_KEY", file=sys.stderr)
                    return 1
                exe = out / f"{EXE_NAME}.exe"
                print("\nVirusTotal: проверяю / загружаю .exe ...")
                vt = scan_file(exe, api_key, wait=True, timeout=240)
                print(f"SHA-256:    {vt['sha256']}")
                print(f"VirusTotal: {vt['url']}")
                if vt.get("summary"):
                    s = vt["summary"]
                    print(f"Результат:  {s['flagged']}/{s['checked']}")
        return code
    print("\n(.exe не собирался; для сборки запусти с --exe)")
    return 0


def _exe_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_showcase(out: Path, stats: dict) -> None:
    """README витрины, лицензия и кадры.

    Счётчики в README подставляются отсюда, а не пишутся руками: витрина, которая
    врёт о том, сколько переведено, хуже отсутствующей. Кадр вставляется только
    если файл есть — иначе на странице висела бы битая картинка.
    """
    press_src = SHOWCASE / "press"
    if press_src.is_dir():
        # Ролик в ветку не кладётся: README его не покажет (нужна ссылка из .txt),
        # а git не забывает блобы — как с .exe в publish_branch.py.
        shutil.copytree(press_src, out / "press", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.mp4"))

    def shot(match: re.Match) -> str:
        """`{{shot:a.gif,a.png|Подпись}}` — первый из перечисленных файлов, что есть.

        Так гифка в шапке подменяет статичный кадр, как только её положили,
        а без неё на месте остаётся кадр.
        """
        names, _, caption = match.group(1).partition("|")
        for name in (s.strip() for s in names.split(",")):
            if (press_src / name).exists():
                return f"![{caption}](press/{name})"
        print(f"   кадра нет, пропускаю: {names}")
        return ""

    def gallery(match: re.Match) -> str:
        """Сетка кадров по два в ряд с подписью под каждым — только из тех, что есть.

        `{{gallery:01.png|Подпись; 02.png|Подпись}}`. Нет ни одного кадра — пусто,
        и раздел, оставшийся без содержимого, выкидывается ниже целиком.
        """
        cells = []
        for item in filter(None, (s.strip() for s in match.group(1).split(";"))):
            name, _, caption = item.partition("|")
            if not (press_src / name).exists():
                print(f"   кадра нет, пропускаю: {name}")
                continue
            cap = html.escape(caption.strip())
            cells.append(f'<td align="center" width="50%"><img src="press/{name}" alt="{cap}">'
                         f"<br><sub>{cap}</sub></td>")
        if not cells:
            return ""
        rows = ["<tr>" + "".join(cells[i:i + 2]) + "</tr>" for i in range(0, len(cells), 2)]
        return "<table>\n" + "\n".join(rows) + "\n</table>"

    text = (SHOWCASE / "README.md").read_text(encoding="utf-8")
    material_progress = ""
    if stats.get("gk2_materials_total"):
        material_progress = (f"Отдельно от PNG сцены и интерфейса учитываются надписи на 3D-моделях: "
                             f"**{stats['gk2_materials_done']} из {stats['gk2_materials_total']} текстур материалов**.")
    text = text.replace("{{materials_progress}}", material_progress)
    for key, value in stats.items():
        text = text.replace("{{" + key + "}}", f"{value:,}".replace(",", " ")
                            if isinstance(value, int) else str(value))
    text = re.sub(r"\{\{gallery:([^}]+)\}\}", gallery, text)
    text = re.sub(r"\{\{shot:([^}]+)\}\}", shot, text)

    # Ролик живёт на CDN гитхаба: файл в репозитории плеером не показывается.
    # Ссылку кладёт человек в release/press/<имя>.txt — см. docs/press-kit.md.
    # `{{video}}` — это video.txt, `{{video:installer}}` — installer.txt.
    def video(match: re.Match) -> str:
        link = press_src / f"{match.group(1) or 'video'}.txt"
        if not link.exists():
            print(f"   ролика нет, пропускаю: {link.name}")
            return ""
        return link.read_text(encoding="utf-8").strip()

    text = re.sub(r"\{\{video(?::([\w-]+))?\}\}", video, text)
    text = drop_empty_sections(text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    exe = out / f"{EXE_NAME}.exe"
    if exe.exists():
        text = text.replace("{{exe_mb}}", f"{exe.stat().st_size / 2**20:.0f}")
        text = text.replace("{{exe_sha256}}", _exe_sha256(exe))

    (out / "README.md").write_text(text, encoding="utf-8", newline="\n")
    shutil.copy2(SHOWCASE / "LICENSE", out / "LICENSE")
    policy = SHOWCASE / "CODE_SIGNING_POLICY.md"
    if policy.exists():
        shutil.copy2(policy, out / "CODE_SIGNING_POLICY.md")
    github_src = SHOWCASE / ".github"
    if github_src.is_dir():
        shutil.copytree(github_src, out / ".github", dirs_exist_ok=True)
    # {{exe_mb}} и {{exe_sha256}} закрываются позже, после сборки .exe — они тут не остаток.
    left = [m for m in re.findall(r"\{\{[^}]+\}\}", text) if m not in ("{{exe_mb}}", "{{exe_sha256}}")]
    if left:
        print(f"   ! в README остались незакрытые подстановки: {left}", file=sys.stderr)


def drop_empty_sections(text: str) -> str:
    """Заголовок, под которым после подстановок ничего не осталось, убрать.

    Раздел «Как это выглядит» состоит из одних кадров и ролика; пока их нет,
    на витрине висел бы голый заголовок. Пустым раздел считается, если до
    следующего заголовка того же или старшего уровня (или до конца) одни
    пустые строки. Заголовки первого уровня не трогаются.
    """
    def empty(match: re.Match) -> str:
        nxt = match.group(2)
        if nxt is None or len(nxt) <= len(match.group(1)):
            return ""
        return match.group(0)

    pattern = re.compile(r"^(#{2,6}) [^\n]*\n(?:[ \t]*\n)*(?=(#{1,6}) |\Z)", re.M)
    while True:
        new = pattern.sub(empty, text)
        if new == text:
            return text
        text = new


def version_of(package: str) -> str:
    from importlib.metadata import version

    try:
        return version(package)
    except Exception:
        return "0"


def write_version_info(work: Path, patcher_out: Path) -> Path:
    """Windows PE version metadata for AAI2-RU.exe (helps SmartScreen/AV reputation)."""
    info = load_json(patcher_out / "data" / "version.json", default={}) or {}
    tag = str(info.get("tag") or "v0.0.0")
    m = re.match(r"^v(\d{4})-(\d{1,2})-(\d{1,2})(?:\.(\d+))?$", tag)
    ver = tuple(int(g or 0) for g in m.groups()) if m else (1, 0, 0, 0)
    ver_str = ".".join(str(x) for x in ver)
    target = work / "version_info.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver},
    prodvers={ver},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0),
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'CanICallYouJim'),
          StringStruct('FileDescription', 'Ace Attorney Investigations 2 Russian Patcher'),
          StringStruct('FileVersion', '{ver_str}'),
          StringStruct('InternalName', '{EXE_NAME}'),
          StringStruct('LegalCopyright', 'MIT License (patcher code)'),
          StringStruct('OriginalFilename', '{EXE_NAME}.exe'),
          StringStruct('ProductName', 'AAI2 Russian Localization'),
          StringStruct('ProductVersion', '{tag}'),
        ],
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])]),
  ],
)
"""
    raw = content.encode("utf-8")
    if not target.exists() or target.read_bytes() != raw:
        target.write_bytes(raw)
    return target


def build_exe(patcher_out: Path, out: Path, *, clean: bool = False) -> int:
    """PyInstaller: один оконный EXE со встроенными данными."""
    # PyInstaller resolves data paths against its spec directory.
    patcher_out, out = patcher_out.resolve(), out.resolve()
    work = out.parent / ".build" / out.name
    if clean and work.exists():
        shutil.rmtree(work, ignore_errors=True)
    version_file = write_version_info(work, patcher_out)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--windowed", "--noconfirm",
        *(["--clean"] if clean else []),
        "--name", EXE_NAME,
        "--icon", str(patcher_out / "assets" / "installer.ico"),
        "--version-file", str(version_file),
        "--distpath", str(out),
        "--workpath", str(work),
        "--specpath", str(work),
        "--add-data", f"{patcher_out / 'data'}{';'}data",
        "--add-data", f"{patcher_out / 'assets'}{';'}assets",
        # Внутри .exe у модулей __file__ указывает в распакованный _MEIPASS,
        # поэтому таблица опкодов должна лечь в его корень — рядом с ними.
        "--add-data", f"{patcher_out / 'opcodes.json'}{';'}.",
        # UnityPy тащит с собой ресурсы (описания типов) и грузит часть модулей
        # по имени в рантайме — анализатор PyInstaller их не видит, и собранный
        # .exe падает на первом же бандле: «No module named UnityPy.resources».
        "--collect-all", "UnityPy",
        # UnityPy импортирует аудиодекодер и при чтении графических бандлов.
        # Без его DLL --check проходит, а настоящая сборка из EXE падает.
        "--collect-all", "fmod_toolkit",
        # etcpak выбирает BC7-кодек через archspec; его JSON тоже нужны в EXE.
        "--collect-all", "archspec",
        "--collect-all", "fontTools",
        # --collect-all fontTools тянет fontTools.varLib.interpolatableHelpers -> scipy (+67 МБ),
        # хотя патчер использует только TTFont и pens.
        "--exclude-module", "scipy",
        # etcpak UnityPy импортирует изнутри функции, в момент упаковки BC7.
        # Без явного имени анализатор может его пропустить, и русские картинки
        # у игрока лягут несжатыми — вчетверо тяжелее.
        "--hidden-import", "etcpak",
        "--paths", str(patcher_out),
        str(patcher_out / f"{ENTRY}.py"),
    ]
    started = time.monotonic()
    print("\n" + " ".join(cmd[:8]) + " ...")
    result = subprocess.run(cmd)
    if result.returncode:
        print("PyInstaller не собрал .exe", file=sys.stderr)
        return result.returncode

    exe = out / f"{EXE_NAME}.exe"
    elapsed = time.monotonic() - started
    print(f"\n-> {exe}  ({exe.stat().st_size / 2**20:.1f} МБ, {elapsed:.1f} с)")

    # Размер .exe подставляется после сборки: в README он должен быть замером,
    # а не обещанием. Заодно это последняя незакрытая подстановка — проверка
    # на остатки в write_showcase про неё знает и ругаться перестанет.
    readme = out / "README.md"
    if readme.exists():
        rendered = readme.read_text(encoding="utf-8")
        rendered = rendered.replace("{{exe_mb}}", f"{exe.stat().st_size / 2**20:.0f}")
        rendered = rendered.replace("{{exe_sha256}}", _exe_sha256(exe))
        readme.write_text(rendered, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
