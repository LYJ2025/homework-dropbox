#!/usr/bin/env python3
# 作业投件箱：仅上传 / 盲传 / 免账号 / 不可改删
# UI: 液态玻璃 (Liquid Glass) 风格
# 文件夹: uploads/ 根目录 = "未分类"(默认), 子目录 = 自定义文件夹
# 删除文件夹时, 其中所有文件一并删除(前端 confirm 明确提示)
import os, io, re, time, shutil, secrets, zipfile, html, json, calendar, mimetypes, copy, hmac, hashlib
from datetime import datetime
from urllib.parse import quote
from flask import Flask, request, send_file, abort, Response, redirect, g, has_request_context
try:
    import magic as _libmagic
except Exception:
    _libmagic = None

BASE = os.path.dirname(os.path.abspath(__file__))
# 数据目录：默认与代码同目录；可用环境变量 DATA_DIR 指向任意可写目录
# （Docker 挂卷、代码目录只读、把数据放独立磁盘等场景都靠它）
DATA_DIR = os.environ.get("DATA_DIR") or BASE
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
TOKEN_FILE = os.path.join(DATA_DIR, ".admin_token")
ROSTER_FILE = os.path.join(DATA_DIR, ".roster")
ANNOUNCE_FILE = os.path.join(DATA_DIR, ".announcement")
CONFIG_FILE = os.path.join(DATA_DIR, ".upload_config")
# 免交名单: {文件夹名: [姓名...]} —— 按文件夹独立, 长期持久化(不随重启丢失)
EXEMPT_FILE = os.path.join(DATA_DIR, ".exempt.json")
# 服务端危险文件类型黑名单(仅前端拦截可被直接 POST 绕过, 故服务端必须再拦一次)
BLOCKED_EXT = {"exe", "bat", "cmd", "com", "scr", "msi", "apk", "jar", "vbs",
               "ps1", "sh", "dll", "so", "php", "jsp", "asp", "aspx", "cgi"}
# 文件头(十六进制)校验: 扩展名 -> [(偏移, 字节)]。防止把别的文件改名成 .png/.pdf 等。
MAGIC_RULES = {
    "png": [(0, b"\x89PNG\r\n\x1a\n")],
    "jpg": [(0, b"\xff\xd8\xff")],
    "jpeg": [(0, b"\xff\xd8\xff")],
    "jpe": [(0, b"\xff\xd8\xff")],
    "gif": [(0, b"GIF87a"), (0, b"GIF89a")],
    "webp": [(0, b"RIFF"), (8, b"WEBP")],
    "bmp": [(0, b"BM")],
    "tif": [(0, b"II*\x00"), (0, b"MM\x00*")],
    "tiff": [(0, b"II*\x00"), (0, b"MM\x00*")],
    "zip": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "docx": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "xlsx": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "pptx": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "odt": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "ods": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "odp": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "epub": [(0, b"PK\x03\x04"), (0, b"PK\x05\x06"), (0, b"PK\x07\x08")],
    "rar": [(0, b"Rar!\x1a\x07")],
    "7z": [(0, b"7z\xbc\xaf\x27\x1c")],
    "gz": [(0, b"\x1f\x8b")],
    "tgz": [(0, b"\x1f\x8b")],
    "tar": [(257, b"ustar")],
    "mp4": [(4, b"ftyp")],
    "m4v": [(4, b"ftyp")],
    "mov": [(4, b"ftyp")],
    "m4a": [(4, b"ftyp")],
    "3gp": [(4, b"ftyp")],
    "heic": [(4, b"ftyp")],
    "heif": [(4, b"ftyp")],
    "avi": [(0, b"RIFF"), (8, b"AVI ")],
    "wav": [(0, b"RIFF"), (8, b"WAVE")],
    "mkv": [(0, b"\x1aE\xdf\xa3")],
    "webm": [(0, b"\x1aE\xdf\xa3")],
    "mp3": [(0, b"ID3"), (0, b"\xff\xfb"), (0, b"\xff\xf3"), (0, b"\xff\xf2"), (0, b"\xff\xfa")],
    "ogg": [(0, b"OggS")],
    "oga": [(0, b"OggS")],
    "opus": [(0, b"OggS")],
    "flac": [(0, b"fLaC")],
    "iso": [(0x8001, b"CD001")],
    "psd": [(0, b"8BPS")],
    "ps": [(0, b"%!PS")],
    "eps": [(0, b"%!PS"), (0, b"\xc5\xd0\xd3\xc6")],
    "rtf": [(0, b"{\\rtf")],
    "doc": [(0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")],
    "xls": [(0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")],
    "ppt": [(0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")],
    "wps": [(0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")],
    "et": [(0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")],
    "dps": [(0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")],
    "woff": [(0, b"wOFF")],
    "woff2": [(0, b"wOF2")],
    "ttf": [(0, b"\x00\x01\x00\x00")],
    "otf": [(0, b"OTTO")],
    "sqlite": [(0, b"SQLite format 3\x00")],
    "db": [(0, b"SQLite format 3\x00")],
}
MAGIC_RULES.update({
    "pdf": [(0, b"%PDF-")],
    "ico": [(0, b"\x00\x00\x01\x00")],
    "aac": [(0, b"\xff\xf1"), (0, b"\xff\xf9")],
    "wma": [(0, b"0&\xb2u\x8ef\xcf\x11")],
    "wmv": [(0, b"0&\xb2u\x8ef\xcf\x11")],
    "asf": [(0, b"0&\xb2u\x8ef\xcf\x11")],
    "ape": [(0, b"MAC ")],
    "mid": [(0, b"MThd")], "midi": [(0, b"MThd")],
    "amr": [(0, b"#!AMR")],
    "flv": [(0, b"FLV")],
    "mpg": [(0, b"\x00\x00\x01\xba")],
    "mpeg": [(0, b"\x00\x00\x01\xba")],
    "vob": [(0, b"\x00\x00\x01\xba")],
    "rmvb": [(0, b".RMF")],
    "bz2": [(0, b"BZh")],
    "xz": [(0, b"\xfd7zXZ\x00")],
    "z": [(0, b"\x1f\x9d")],
    "lz": [(0, b"LZIP")],
    "lzma": [(0, b"\x5d\x00\x00")],
    "cab": [(0, b"MSCF")],
    "deb": [(0, b"!<arch>\ndebian-binary")],
    "rpm": [(0, b"\xed\xab\xee\xdb")],
    "pkg": [(0, b"xar!")],
    "vhdx": [(0, b"vhdxfile")],
    "vmdk": [(0, b"KDMV")],
    "vdi": [(0, b"<<< Oracle VM VirtualBox Disk Image >>>")],
    "qcow2": [(0, b"QFI\xfb")],
    "mobi": [(60, b"BOOKMOBI"), (60, b"TEXtREAd")],
    "azw3": [(60, b"BOOKMOBI")],
    "djvu": [(0, b"AT&TFORM")],
    "mdb": [(4, b"Standard Jet DB")],
    "accdb": [(4, b"Standard ACE DB")],
    "pst": [(0, b"!BDN")],
    "ost": [(0, b"!BDN")],
    "jks": [(0, b"\xfe\xed\xfe\xed")],
    "lnk": [(0, b"L\x00\x00\x00\x01\x14\x02\x00")],
    "nes": [(0, b"NES\x1a")],
    "gba": [(0xA0, b"\x24\xff\xae\x51")],
    "nds": [(0xC0, b"NTR"), (0xC0, b"TWL")],
    "class": [(0, b"\xca\xfe\xba\xbe")],
    "elf": [(0, b"\x7fELF")],
    "so": [(0, b"\x7fELF")],
    "exe": [(0, b"MZ")],
    "dll": [(0, b"MZ")],
    "sys": [(0, b"MZ")],
    "dylib": [(0, b"\xfe\xed\xfa\xce"), (0, b"\xce\xfa\xed\xfe"),
              (0, b"\xfe\xed\xfa\xcf"), (0, b"\xcf\xfa\xed\xfe")],
    "macho": [(0, b"\xfe\xed\xfa\xce"), (0, b"\xce\xfa\xed\xfe"),
              (0, b"\xfe\xed\xfa\xcf"), (0, b"\xcf\xfa\xed\xfe")],
    "a": [(0, b"!<arch>\n")],
    "fig": [(0, b"fig-kiwi")],
    "blend": [(0, b"BLENDER")],
    "fbx": [(0, b"Kaydara FBX Binary  \x00")],
    "glb": [(0, b"glTF")],
    "3ds": [(0, b"\x4d\x4d")],
    "dwg": [(0, b"AC10")],
})
TEXT_EXTS = {
    "txt", "csv", "tsv", "md", "markdown", "tex", "fb2", "html", "htm",
    "css", "js", "mjs", "cjs", "jsx", "ts", "tsx", "vue", "svelte",
    "xml", "json", "yaml", "yml", "toml", "rss", "atom",
    "c", "h", "cpp", "hpp", "cc", "cxx", "cs", "java", "kt", "swift",
    "go", "rs", "py", "pyw", "rb", "pl", "lua", "r", "m", "mm",
    "scala", "dart", "sql", "asm", "s",
    "ini", "cfg", "conf", "properties", "env", "reg", "plist",
    "lock", "bak", "tmp", "temp", "old", "swp",
    "eml", "mbox", "vcf", "ics", "pem", "crt", "cer", "key", "csr",
    "srt", "ass", "vtt", "sub", "nfo", "torrent", "url", "desktop",
    "md5", "sha1", "sha256", "sfv", "cue", "ovf", "dae", "gltf",
    "step", "stp", "iges", "igs", "dxf", "obj", "ma", "stl", "fbx",
    "vmdk", "log", "rtf",
}
# 没有稳定文件头的格式: 内容识别为未知二进制时, 允许其声明扩展名
OPAQUE_EXTS = {
    "max", "mb", "skp", "sav", "rom", "dat", "part", "crdownload",
    "download", "tmp", "temp", "old", "bak", "swp", "lock", "fnt",
    "pyc", "pyo", "pdb", "lib", "img", "bin", "raw", "stl", "3ds",
    "indd", "fig", "afdesign", "afphoto", "cdr", "dwg", "vmdk",
    "vdi", "vhd", "vhdx", "qcow2", "pkg", "eot", "db", "blend", "glb", "fbx", "dmg",
    "obj", "sfc", "plist", "mb", "skp", "max", "sav", "rom",
}
# 同一真实格式允许的扩展名别名
_FTYP = {"mp4", "m4v", "mov", "m4a", "3gp"}
_ASF = {"wma", "wmv", "asf"}
_TIFF = {"tif", "tiff", "cr2", "nef", "arw", "dng", "raw"}
FAMILY_ALIASES = {
    "jpg": {"jpg", "jpeg", "jpe", "jfif"},
    "tif": _TIFF,
    "mp4": _FTYP,
    "heic": {"heic", "heif"},
    "avif": {"avif"},
    "doc": {"doc", "wps"},
    "xls": {"xls", "et"},
    "ppt": {"ppt", "dps"},
    "zip": {"zip", "cbz", "pages", "numbers", "key", "sketch", "xd",
            "afdesign", "afphoto"},
    "rar": {"rar", "cbr"},
    "gz": {"gz", "tgz"},
    "tar": {"tar", "ova"},
    "exe": {"exe", "dll", "sys", "com", "scr", "fon"},
    "so": {"so", "elf", "o", "appimage"},
    "dylib": {"dylib", "macho"},
    "a": {"a", "lib"},
    "db": {"db", "sqlite", "sqlite3"},
    "sqlite": {"db", "sqlite", "sqlite3"},
    "mdb": {"mdb", "accdb"},
    "accdb": {"mdb", "accdb"},
    "pst": {"pst", "ost"},
    "ost": {"pst", "ost"},
    "pem": {"pem", "key", "crt", "cer", "csr"},
    "der": {"der", "p12", "pfx", "key", "crt", "cer", "csr"},
    "html": {"html", "htm"},
    "xml": {"xml", "rss", "atom", "dae", "ovf", "plist", "fb2"},
    "json": {"json", "gltf"},
    "ts": {"ts", "mts"},
    "iso": {"iso", "img", "bin"},
    "pdf": {"pdf", "ai"},
    "ps": {"ps", "eps", "ai"},
    "svg": {"svg"},
    "txt": TEXT_EXTS,
    "key": {"key"},
    "mp3": {"mp3"},
    "wav": {"wav"},
    "flac": {"flac"},
    "aac": {"aac"},
    "ogg": {"ogg", "oga", "opus"},
    "wma": _ASF,
    "wmv": _ASF,
    "avi": {"avi"},
    "mkv": {"mkv", "webm"},
    "webm": {"mkv", "webm"},
    "flv": {"flv"},
    "mpg": {"mpg", "mpeg", "vob"},
    "mpeg": {"mpg", "mpeg", "vob"},
    "vob": {"mpg", "mpeg", "vob"},
    "mts": {"ts", "mts"},
    "rmvb": {"rmvb"},
    "djvu": {"djvu"},
    "mobi": {"mobi", "azw3"},
    "azw3": {"mobi", "azw3"},
    "epub": {"epub"},
    "docx": {"docx"},
    "xlsx": {"xlsx"},
    "pptx": {"pptx"},
    "odt": {"odt"},
    "ods": {"ods"},
    "odp": {"odp"},
    "pages": {"pages", "zip"},
    "numbers": {"numbers", "zip"},
    "sketch": {"sketch", "zip"},
    "xd": {"xd", "zip"},
    "afdesign": {"afdesign", "zip"},
    "afphoto": {"afphoto", "zip"},
    "cbz": {"cbz", "zip"},
    "cbr": {"cbr", "rar"},
    "jks": {"jks"},
    "lnk": {"lnk"},
    "nes": {"nes"},
    "gba": {"gba"},
    "nds": {"nds"},
    "ttf": {"ttf"},
    "otf": {"otf"},
    "woff": {"woff"},
    "woff2": {"woff2"},
}
FAMILY_ALIASES.update({
    "ai": {"ai", "pdf", "ps", "eps"},
    "gltf": {"gltf", "json"},
    "json": {"json", "gltf"} | TEXT_EXTS,
    "srt": {"srt", "ass", "vtt", "sub"},
    "ass": {"srt", "ass", "vtt", "sub"},
    "vtt": {"srt", "ass", "vtt", "sub"},
    "sub": {"srt", "ass", "vtt", "sub"},
    "fb2": {"fb2", "xml"},
    "plist": {"plist", "xml"},
    "step": {"step", "stp"},
    "stp": {"step", "stp"},
    "torrent": {"torrent"},
    "eml": {"eml", "mbox"},
    "dae": {"xml", "rss", "atom", "dae", "ovf", "plist", "fb2"},
    "ovf": {"xml", "rss", "atom", "dae", "ovf", "plist", "fb2"},
    "msg": {"msg"},
    "msi": {"msi"},
    "eot": {"eot"},
    "dmg": {"dmg"},
    "pkg": {"pkg"},
    "deb": {"deb"},
    "rpm": {"rpm"},
    "mts": {"ts", "mts"},
    "midi": {"mid", "midi"},
    "mpeg": {"mpg", "mpeg", "vob"},
    "oga": {"ogg", "oga", "opus"},
})
EXT_CANON = {
    "jpeg": "jpg", "jpe": "jpg", "jfif": "jpg", "tiff": "tif",
    "htm": "html", "mpeg": "mpg", "midi": "mid", "oga": "ogg",
    "sqlite3": "sqlite", "cr2": "tif", "nef": "tif", "arw": "tif",
    "dng": "tif",
}
MIME_EXT = {
    "application/pdf": "pdf",
    "application/zip": "zip",
    "application/x-zip-compressed": "zip",
    "application/x-rar": "rar", "application/vnd.rar": "rar",
    "application/x-rar-compressed": "rar",
    "application/x-7z-compressed": "7z",
    "application/gzip": "gz", "application/x-gzip": "gz",
    "application/x-bzip2": "bz2", "application/x-xz": "xz",
    "application/x-compress": "z", "application/x-lzip": "lz",
    "application/x-lzma": "lzma", "application/vnd.ms-cab-compressed": "cab",
    "application/x-iso9660-image": "iso", "application/x-cd-image": "iso",
    "application/x-apple-diskimage": "dmg", "application/x-xar": "pkg",
    "application/x-debian-package": "deb", "application/x-rpm": "rpm",
    "application/vnd.android.package-archive": "apk",
    "application/java-archive": "jar", "application/x-msdownload": "exe",
    "application/x-dosexec": "exe", "application/x-executable": "elf",
    "application/x-pie-executable": "elf", "application/x-sharedlib": "so",
    "application/x-mach-binary": "dylib", "application/java-vm": "class",
    "application/x-archive": "a", "application/vnd.ms-outlook": "msg",
    "application/x-msaccess": "mdb", "application/x-sqlite3": "sqlite",
    "application/x-bittorrent": "torrent", "message/rfc822": "eml",
    "application/pkcs12": "p12", "application/x-pem-file": "pem",
    "application/pkix-cert": "cer", "application/x-java-keystore": "jks",
    "application/vnd.ms-fontobject": "eot", "font/ttf": "ttf",
    "font/otf": "otf", "font/woff": "woff", "font/woff2": "woff2",
    "image/x-canon-cr2": "cr2", "image/x-nikon-nef": "nef",
    "image/x-sony-arw": "arw", "image/x-adobe-dng": "dng",
    "image/vnd.adobe.photoshop": "psd", "application/postscript": "ps",
    "application/illustrator": "ai", "image/x-eps": "eps",
    "image/vnd.dwg": "dwg", "application/acad": "dwg",
    "application/x-indesign": "indd", "model/stl": "stl",
    "model/gltf-binary": "glb", "model/gltf+json": "gltf",
    "application/x-blender": "blend", "application/x-3ds": "3ds",
    "application/x-fbx": "fbx", "application/x-vmdk": "vmdk",
    "application/x-vdi": "vdi", "application/x-vhd": "vhd",
    "application/x-vhdx": "vhdx", "application/x-qcow": "qcow2",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/vnd.oasis.opendocument.spreadsheet": "ods",
    "application/vnd.oasis.opendocument.presentation": "odp",
    "application/epub+zip": "epub", "application/msword": "doc",
    "application/vnd.ms-excel": "xls", "application/vnd.ms-powerpoint": "ppt",
    "application/rtf": "rtf", "text/rtf": "rtf",
    "application/x-mobipocket-ebook": "mobi", "image/vnd.djvu": "djvu",
    "application/x-nes-rom": "nes", "application/x-gameboy-advance-rom": "gba",
    "application/x-nintendo-ds-rom": "nds", "text/calendar": "ics",
    "text/vcard": "vcf", "application/x-subrip": "srt",
    "text/vtt": "vtt", "image/heic": "heic", "image/heif": "heif",
    "image/avif": "avif", "audio/x-ape": "ape", "audio/x-wma": "wma",
    "audio/x-ms-wma": "wma", "audio/mp4": "m4a", "audio/aac": "aac",
    "audio/aacp": "aac", "audio/midi": "mid", "audio/x-midi": "mid",
    "audio/amr": "amr", "audio/opus": "opus", "audio/ogg": "ogg",
    "audio/flac": "flac", "audio/wav": "wav", "audio/x-wav": "wav",
    "audio/mpeg": "mp3", "video/mp4": "mp4", "video/quicktime": "mov",
    "video/x-msvideo": "avi", "video/x-matroska": "mkv",
    "video/webm": "webm", "video/x-ms-wmv": "wmv",
    "video/x-ms-asf": "wmv", "video/x-flv": "flv", "video/mpeg": "mpg",
    "video/mp2t": "ts", "video/3gpp": "3gp",
    "application/vnd.rn-realmedia-vbr": "rmvb",
}
MIME_EXT.update({
    "application/json": "json", "application/xml": "xml",
    "application/javascript": "js", "image/svg+xml": "svg",
    "application/x-msi": "msi", "application/x-raw-disk-image": "img",
    "application/x-qemu-disk": "qcow2", "application/x-virtualbox-vdi": "vdi",
    "application/x-virtualbox-vhd": "vhd", "application/x-vmdk": "vmdk",
})
# 默认班级(名单未写班级时用它)
CLASS_FILE = os.path.join(DATA_DIR, ".class_default")
DEFAULT_CLASS = "班级"
# 文件夹专属命名模板: {"文件夹名": "班级 姓名 学号"} —— 覆盖全局模板
FOLDER_TPL_FILE = os.path.join(DATA_DIR, ".folder_tpl.json")
# 文件夹提交截止时间: {"文件夹名": "2026-11-08 23:59"} —— 精确到分钟
FOLDER_DEADLINE_FILE = os.path.join(DATA_DIR, ".folder_deadline.json")
# 文件夹允许的扩展名: {"文件夹名": [".png", ".jpg"]} —— 空/不存在 = 不限制
FOLDER_EXT_FILE = os.path.join(DATA_DIR, ".folder_ext.json")
# 文件夹创建年月: {"文件夹名": "YYYY-MM"} —— 建夹时写入, 不随里面的文件增删漂移
FOLDER_META_FILE = os.path.join(DATA_DIR, ".folder_meta.json")
os.makedirs(UPLOAD_DIR, exist_ok=True)

if not os.path.exists(TOKEN_FILE):
    with open(TOKEN_FILE, "w") as f:
        f.write(secrets.token_urlsafe(24))
ADMIN_TOKEN = open(TOKEN_FILE).read().strip()

app = Flask(__name__)
# 体积限制由上传路由手动执行(学生端最高 2048MB, 管理端不限)
# MAX_UPLOAD_MB 是同学端硬上限, 默认 2048; 设置页 max_mb 只能在此范围内调。
try:
    _srv_max_mb = max(1, int(os.environ.get("MAX_UPLOAD_MB", "2048")))
except ValueError:
    _srv_max_mb = 2048
SRV_MAX_BYTES = _srv_max_mb * 1024 * 1024

def student_upload_limit() -> int:
    """同学端单文件上限(字节): 跟随管理页「上传设置」的 max_mb, 并以
    MAX_UPLOAD_MB 作兜底硬上限(防止老师误设极大值占满磁盘)。管理端不受此限。"""
    try:
        mb = int(load_config().get("max_mb") or 200)
    except (ValueError, TypeError):
        mb = 200
    return min(max(1, mb), _srv_max_mb) * 1024 * 1024


def upload_content_length_exceeded() -> bool:
    """仅查声明的 Content-Length(不解析 multipart), 用于在 request.files 之前快速拦截。
    管理端不限。伪造 Content-Length 由 upload_size_exceeded 的实读检查兜底。"""
    if is_admin():
        return False
    return (request.content_length or 0) > student_upload_limit()


def upload_size_exceeded(f) -> bool:
    """同学端是否超过体积上限(管理端 is_admin 一律 False=不限)。
    两道检查: ①声明的 Content-Length(快, 正常客户端直接挡住);
              ②流的真实字节数(防伪造 Content-Length / chunked 传输)。
    调用方须保证 f 尚未落盘; 本函数会把流指针复位到 0, 便于随后 f.save()。"""
    if is_admin():
        return False
    limit = student_upload_limit()
    if (request.content_length or 0) > limit:
        return True
    try:
        f.stream.seek(0, os.SEEK_END)
        size = f.stream.tell()
        f.stream.seek(0)
    except Exception:
        return False
    return size > limit

def _req_cache(key: str, loader):
    """同一次请求内同一个文件只真正读一次。
    管理页渲染时 .folder_meta.json / .folder_deadline.json 会被每个文件夹
    反复读几十上百遍, 缓存后只需 1 次。跨请求自动失效(挂在 flask.g 上),
    不会有读到旧数据的问题; 返回深拷贝, 免得调用方保存时改到缓存。"""
    if not has_request_context():
        return loader()
    cache = getattr(g, "_load_cache", None)
    if cache is None:
        cache = {}
        g._load_cache = cache
    if key not in cache:
        cache[key] = loader()
    return copy.deepcopy(cache[key])

def _req_cache_clear():
    """任何写操作之后清空, 保证同一次请求里随后读到的是新值"""
    if not has_request_context():
        return
    cache = getattr(g, "_load_cache", None)
    if cache:
        cache.clear()


def _req_cache(key: str, loader):
    """同一次请求内同一个文件只真正读一次。
    管理页渲染时 .folder_meta.json / .folder_deadline.json 会被每个文件夹
    反复读几十上百遍, 缓存后只需 1 次。跨请求自动失效(挂在 flask.g 上),
    不会有读到旧数据的问题; 返回深拷贝, 免得调用方保存时改到缓存。"""
    if not has_request_context():
        return loader()
    cache = getattr(g, "_load_cache", None)
    if cache is None:
        cache = {}
        g._load_cache = cache
    if key not in cache:
        cache[key] = loader()
    return copy.deepcopy(cache[key])

def _req_cache_clear():
    """任何写操作之后清空, 保证同一次请求里随后读到的是新值"""
    if not has_request_context():
        return
    cache = getattr(g, "_load_cache", None)
    if cache:
        cache.clear()

@app.errorhandler(401)
def _need_login(e):
    """没登录时: 管理页跳到登录页, API 返回 JSON(前端另作处理)"""
    p = request.path or ""
    if p.startswith("/api/"):
        return Response(json.dumps({"ok": False,
                                    "error": {"code": "unauthorized", "message": "请先登录"}},
                                   ensure_ascii=False), status=401, mimetype="application/json")
    if p.startswith("/admin"):
        nxt = request.full_path.rstrip("?")
        return redirect("/admin/login?next=" + quote(nxt))
    return e

@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(413)
def _json_reject(e):
    """上传接口的拒绝原因用 JSON 返回, 前端弹窗才能给出精确文案
    (不然浏览器会拿 Flask 的 HTML 错误页, 带出 '400 Bad Request' 前缀)"""
    p = request.path or ""
    if p.startswith("/upload") or p.startswith("/api/"):
        if getattr(e, "code", 0) == 413:
            msg = "文件过大，服务器拒绝接收"
        else:
            msg = getattr(e, "description", "") or str(e)
        return Response(json.dumps({"status": "error", "message": msg},
                                   ensure_ascii=False),
                        status=getattr(e, "code", 400),
                        mimetype="application/json")
    return e

def parse_roster_full(txt: str):
    """名单文本按行解析为 [(姓名, 学号, 班级), ...]; 学号/班级可为 ''(未提供)。
    每行: 姓名、学号、班级用空格/制表符/逗号分隔, 顺序不限。
    班级的判定: 长度≥3 且含「班」或「级」(如 2026级计算机班), 其余非数字段并入姓名。
    姓名去重保序。"""
    out, seen = [], set()
    for line in (txt or "").splitlines():
        line = line.strip()
        if not line:
            continue
        toks = [t for t in re.split(r"[\s,，;；\t]+", line) if t]
        digits = [t for t in toks if t.isdigit()]
        cls, rest = "", []
        for t in toks:
            if t.isdigit():
                continue
            if not cls and len(t) >= 3 and ("班" in t or "级" in t):
                cls = t
            else:
                rest.append(t)
        name = "".join(rest)
        sid = digits[0] if digits else ""
        if name and name not in seen:
            seen.add(name)
            out.append((name, sid, cls))
    return out

def parse_roster(txt: str):
    """兼容旧接口: [(姓名, 学号), ...]"""
    return [(n, s) for n, s, _ in parse_roster_full(txt)]

def load_roster_pairs():
    """应交名单(姓名, 学号)配对; 学号为空表示该行未提供学号"""
    try:
        txt = open(ROSTER_FILE).read()
    except OSError:
        return []
    return parse_roster(txt)

def load_roster():
    """应交名单: 仅姓名(去重保序)"""
    return [n for n, _ in load_roster_pairs()]

# ---------- 班级(用于命名模板里的「班级」关键字) ----------
def load_default_class() -> str:
    """默认班级: 名单里没写班级时用它"""
    try:
        v = open(CLASS_FILE, encoding="utf-8").read().strip()
        return v[:40] or DEFAULT_CLASS
    except OSError:
        return DEFAULT_CLASS

def save_default_class(v: str):
    """保存默认班级; 留空则恢复内置默认"""
    v = (v or "").strip()[:40]
    try:
        if v:
            with open(CLASS_FILE, "w", encoding="utf-8") as f:
                f.write(v)
        else:
            os.remove(CLASS_FILE)
    except OSError:
        pass

def class_map() -> dict:
    """{姓名: 班级}; 名单第3列为准, 该行没写班级则用默认班级"""
    dflt = load_default_class()
    try:
        txt = open(ROSTER_FILE, encoding="utf-8").read()
    except OSError:
        return {}
    return {n: (c or dflt) for n, _s, c in parse_roster_full(txt)}

def class_of(name: str) -> str:
    return class_map().get(name) or load_default_class()

# ---------- 公告栏 ----------
def load_announcement():
    """读取公告 {'text', 'time'}; 无公告返回 None"""
    try:
        data = json.load(open(ANNOUNCE_FILE))
        if isinstance(data, dict) and str(data.get("text", "")).strip():
            return {"text": str(data["text"])[:2000],
                    "time": str(data.get("time", ""))[:20]}
    except (OSError, ValueError):
        pass
    return None

def save_announcement(text: str):
    """发布公告; 内容为空 = 撤下公告"""
    text = (text or "").strip()[:2000]
    if not text:
        try:
            os.remove(ANNOUNCE_FILE)
        except OSError:
            pass
        return
    with open(ANNOUNCE_FILE, "w") as f:
        json.dump({"text": text,
                   "time": time.strftime("%Y-%m-%d %H:%M")}, f,
                  ensure_ascii=False)

# ---------- 上传配置(开关 + 命名模板 + 客户端上限) ----------
def _clamp(v, lo, hi, default):
    """把配置值限制在 [lo, hi]; 非法回退默认"""
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))

DEFAULT_CONFIG = {"recognize": True, "normalize": True,
                  "template": "学号 姓名",
                  "max_mb": 200}
TPL_KEYWORDS = ("班级", "姓名", "学号", "文件名称", "日期")

def load_config():
    """读取上传配置; 文件缺失/损坏时回退默认值"""
    cfg = dict(DEFAULT_CONFIG)
    try:
        data = json.load(open(CONFIG_FILE))
        if isinstance(data, dict):
            if "recognize" in data:
                cfg["recognize"] = bool(data["recognize"])
            if "normalize" in data:
                cfg["normalize"] = bool(data["normalize"])
            if isinstance(data.get("template"), str) and data["template"].strip():
                cfg["template"] = data["template"]
            if "max_mb" in data:
                cfg["max_mb"] = _clamp(data["max_mb"], 10, 2048, cfg["max_mb"])
    except (OSError, ValueError):
        pass
    return cfg

def save_config(cfg):
    with open(CONFIG_FILE, "w") as f:
        json.dump({"recognize": bool(cfg.get("recognize")),
                   "normalize": bool(cfg.get("normalize")),
                   "template": str(cfg.get("template") or DEFAULT_CONFIG["template"]),
                   "max_mb": _clamp(cfg.get("max_mb"), 10, 2048, DEFAULT_CONFIG["max_mb"])},
                  f, ensure_ascii=False)

def load_exempt() -> dict:
    """读取免交名单 {文件夹名: [姓名...]}。
    按文件夹独立保存, 长期有效(落盘 .exempt.json), 只影响该文件夹的核对口径。"""
    try:
        data = json.load(open(EXEMPT_FILE, encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): [str(x) for x in v if str(x).strip()]
                    for k, v in data.items() if isinstance(v, list)}
    except (OSError, ValueError):
        pass
    return {}

def save_exempt(data: dict):
    """原子写入免交名单(先写临时文件再替换, 避免半截 JSON)"""
    tmp = EXEMPT_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, EXEMPT_FILE)

def exempt_of(folder: str, roster: list) -> list:
    """取该文件夹的免交名单(只保留仍在名单里的人, 顺序按名单)"""
    cur = set(load_exempt().get(folder, []))
    return [n for n in roster if n in cur]

def today_str() -> str:
    """当天日期, 格式 年.月.日(不补零)"""
    t = time.localtime()
    return f"{t.tm_year}.{t.tm_mon}.{t.tm_mday}"

def render_template(tpl: str, rname: str, sid: str, stem: str,
                    cls: str = "") -> str:
    """把模板里的五个关键字替换为实际值, 其余字符(连接符号)原样保留。
    例: 模板「班级 姓名 学号」+ 2026级计算机班/张三/17 → 「2026级计算机班 张三 17」

    必须单遍替换: 原来的 out.replace 串行替换会让"替换进去的值"再被后面的关键字扫一遍,
    例如模板「文件名称」+ 主名「我的姓名表」会变成「我的张三表」(姓名被吃),
    主名「学号」会整个变成学号。正则里长关键字在前, 防止「文件名称」被「姓名」拆开。"""
    kw = {"班级": cls, "文件名称": stem, "姓名": rname,
          "学号": sid, "日期": today_str()}
    out = re.sub(r"文件名称|班级|姓名|学号|日期", lambda m: kw[m.group(0)] or "", tpl)
    return re.sub(r"\s{2,}", " ", out).strip()

def template_valid(tpl: str) -> bool:
    """模板合法性: 至少含一个关键字, 且不含文件系统非法字符"""
    if not any(k in tpl for k in TPL_KEYWORDS):
        return False
    return not re.search(r'[\\/:*?"<>|\r\n\t]', tpl)

# ---------- 文件夹专属命名模板 ----------
def load_folder_tpls():
    """（带请求内缓存, 见 _req_cache）"""
    return _req_cache("tpls", _read_folder_tpls)

def _read_folder_tpls() -> dict:
    """{文件夹名: 模板}; 只保留合法模板"""
    try:
        data = json.load(open(FOLDER_TPL_FILE, encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v).strip() for k, v in data.items()
                    if str(v).strip()}
    except (OSError, ValueError):
        pass
    return {}

def save_folder_tpls(d: dict):
    """原子写入"""
    _req_cache_clear()
    tmp = FOLDER_TPL_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FOLDER_TPL_FILE)

def normalize_md(raw: str) -> str:
    """把 11.30 / 11-30 / 11/30 / 11月30日 统一成 11.30; 非法返回空串"""
    s = (raw or "").strip().replace("月", ".").replace("日", "")
    s = s.replace("／", ".").replace("/", ".").replace("-", ".").replace("．", ".")
    s = re.sub(r"\s+", "", s)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", s)
    if not m:
        return ""
    mo, day = int(m.group(1)), int(m.group(2))
    if not (1 <= mo <= 12):
        return ""
    if not (1 <= day <= calendar.monthrange(2000, mo)[1]):
        return ""
    return f"{mo}.{day}"

def _deadline_year(folder: str, mo: int) -> int:
    """截止年份取建夹年份; 若截止月份早于建夹月份, 算下一年"""
    ym = folder_ym(folder)
    if ym and len(ym) >= 7:
        try:
            y, fm = int(ym[:4]), int(ym[5:7])
            return y + (1 if mo < fm else 0)
        except ValueError:
            pass
    return datetime.now().year

def resolve_deadline(folder: str, raw: str):
    """'2026-11-08 23:59' / '2026-11-08' / 旧 '11.30' -> datetime; 非法返回 None"""
    s = (raw or "").strip().replace("T", " ")
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2})(?::\d{2})?)?", s)
    if m:
        y, mo, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4)) if m.group(4) is not None else 23
        mi = int(m.group(5)) if m.group(5) is not None else 59
        try:
            return datetime(y, mo, day, hh, mi, 0)
        except ValueError:
            return None
    md = normalize_md(s)
    if not md:
        return None
    mo, day = (int(x) for x in md.split("."))
    try:
        return datetime(_deadline_year(folder, mo), mo, day, 23, 59, 0)
    except ValueError:
        return None

def load_folder_deadlines():
    """（带请求内缓存, 见 _req_cache）"""
    return _req_cache("deadlines", _read_folder_deadlines)

def _read_folder_deadlines() -> dict:
    """{文件夹名: 'YYYY-MM-DD HH:MM'}; 兼容旧的 'YYYY-MM-DD' / '月.日'"""
    try:
        data = json.load(open(FOLDER_DEADLINE_FILE, encoding="utf-8"))
        if isinstance(data, dict):
            out = {}
            for k, v in data.items():
                folder = str(k).strip()
                dt = resolve_deadline(folder, str(v).strip())
                if dt:
                    out[folder] = dt.strftime("%Y-%m-%d %H:%M")
            return out
    except (OSError, ValueError):
        pass
    return {}

def save_folder_deadlines(d: dict):
    """原子写入"""
    _req_cache_clear()
    tmp = FOLDER_DEADLINE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FOLDER_DEADLINE_FILE)

def deadline_md(folder: str) -> str:
    """该文件夹的截止文本(月.日 时:分); 没设置为空串"""
    s = load_folder_deadlines().get((folder or "").strip(), "")
    if not s:
        return ""
    try:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M")
        return f"{dt.month}.{dt.day} {dt:%H:%M}"
    except ValueError:
        return ""

def deadline_text(iso: str) -> str:
    """'2026-11-30 18:00' -> '2026年11月30日 18:00'; 解析失败就原样返回"""
    try:
        day, tm = (iso or "").split(" ", 1)
        y, m, d = day.split("-")
        return f"{y}年{int(m)}月{int(d)}日 {tm}"
    except (ValueError, AttributeError):
        return iso or ""

def deadline_dt(folder: str):
    """该文件夹截止时刻; 没设置为 None"""
    s = load_folder_deadlines().get((folder or "").strip(), "")
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M")
    except ValueError:
        return None

def deadline_ym(folder: str) -> str:
    """该文件夹截止时刻所在年月 'YYYY-MM'; 没设置/解析失败返回空串。
    用于按月筛选: 跨月作业(如 11.28 创建、12.3 截止)在两个月份都该出现,
    所以筛选时把"创建年月"和"截止年月"一起算进来。"""
    dt = deadline_dt(folder)
    return f"{dt.year:04d}-{dt.month:02d}" if dt else ""


def deadline_ts(folder: str) -> int:
    """截止时刻的毫秒时间戳; 没设置为 0"""
    dt = deadline_dt(folder)
    return int(dt.timestamp() * 1000) if dt else 0

def folder_closed(folder: str) -> bool:
    """是否已过截止时刻"""
    dt = deadline_dt(folder)
    return bool(dt and datetime.now() > dt)

def folder_complete(folder: str) -> bool:
    """该文件夹是否已全部收齐(名单里除免交外都已提交)。
    名单为空/全部免交不算收齐, 避免规则被误隐藏。
    请求内 memoize: 管理页一次渲染会对每个文件夹调多次 folder_rule_inactive,
    文件在一次请求内不会变, 因此只算一次。写操作后 _req_cache_clear() 会清掉。"""
    def _calc():
        roster = load_roster()
        if not roster:
            return False
        ex = set(exempt_of(folder, roster))
        effective = [n for n in roster if n not in ex]
        if not effective:
            return False
        files = [(rel, fn, p, mt, sz) for rel, fn, p, mt, sz in iter_all_files()
                 if match_folder(rel, folder)]
        submitted, _matched, _unknown = match_roster(roster, files, load_roster_pairs())
        return all(n in submitted for n in effective)
    return _req_cache("folder_complete:" + folder, _calc)


def folder_rule_inactive(folder: str) -> bool:
    """规则是否已失效: 已过截止时刻 或 已全部收齐。失效的规则从设置列表隐藏,
    但配置保留; 延后截止/文件变少后自动重新显示。"""
    return folder_closed(folder) or folder_complete(folder)

def normalize_exts(raw: str):
    """把 '.png,.jpg' 规范化成 ['.png', '.jpg']; 非法返回 ([], 原因)"""
    s = (raw or "").strip().replace("，", ",").replace("；", ",").replace(";", ",")
    parts = [x for x in re.split(r"[,\s]+", s) if x]
    out = []
    for p in parts:
        p = p.strip().lower()
        if not p.startswith("."):
            return [], "每个格式都必须以 . 开头，例如 .png,.pdf"
        e = p[1:]
        if not re.fullmatch(r"[a-z0-9]+", e):
            return [], "扩展名只能包含字母和数字，例如 .png"
        if e in BLOCKED_EXT:
            return [], "不能放行危险扩展名 ." + e
        if p not in out:
            out.append(p)
    return out, ""

def load_folder_exts():
    """（带请求内缓存, 见 _req_cache）"""
    return _req_cache("exts", _read_folder_exts)

def _read_folder_exts() -> dict:
    """{文件夹名: ['.png', ...]}; 没有配置/配置为空 = 不限制"""
    try:
        data = json.load(open(FOLDER_EXT_FILE, encoding="utf-8"))
        if isinstance(data, dict):
            out = {}
            for k, v in data.items():
                raw = ",".join(str(x) for x in v) if isinstance(v, list) else str(v)
                exts, _err = normalize_exts(raw)
                if exts:
                    out[str(k).strip()] = exts
            return out
    except (OSError, ValueError):
        pass
    return {}

def save_folder_exts(d: dict):
    """原子写入"""
    _req_cache_clear()
    tmp = FOLDER_EXT_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FOLDER_EXT_FILE)

def exts_text(folder: str) -> str:
    """.png,.jpg 形式的文本; 不限制返回空串"""
    return ",".join(load_folder_exts().get((folder or "").strip(), []))

def ext_allowed(folder: str, filename: str) -> bool:
    """该文件夹是否允许这个扩展名; 未配置 = 全部允许"""
    exts = load_folder_exts().get((folder or "").strip(), [])
    if not exts:
        return True
    return os.path.splitext(filename or "")[1].lower() in exts

def ext_reject_msg(exts, cur_ext: str) -> str:
    """扩展名不在允许列表时的提示(与前端 extRejectMsg 保持一致)"""
    allowed = "/".join("." + str(x).lstrip(".") for x in exts)
    cur = ("." + str(cur_ext).lstrip(".")) if cur_ext else "（没有扩展名）"
    return ("当前文件夹仅支持以下扩展名『" + allowed + "』，"
            "你上传的文件扩展名为『" + cur + "』，不合法。\n"
            "修改扩展名请勿直接将文件重命名修改，应该使用特定的工具进行修改文件格式。"
            "直接使用重命名修改扩展名是无效的。")

def illegal_files(folder: str):
    """当前文件夹内扩展名不符合限制的文件: [(文件名, 字节数)]"""
    folder = (folder or "").strip()
    exts = load_folder_exts().get(folder, [])
    if not folder or not exts:
        return []
    path = os.path.join(UPLOAD_DIR, folder)
    if not os.path.isdir(path):
        return []
    out = []
    for fn in os.listdir(path):
        fp = os.path.join(path, fn)
        if fn.startswith(".") or not os.path.isfile(fp):
            continue
        if os.path.splitext(fn)[1].lower() not in exts:
            try:
                sz = os.path.getsize(fp)
            except OSError:
                sz = 0
            out.append((fn, sz))
    return sorted(out, key=lambda x: x[0].lower())

def read_upload_head(f, n: int = 40000) -> bytes:
    """读取上传文件头部用于十六进制校验, 读完复位到开头"""
    try:
        f.seek(0)
        head = f.read(n)
    except Exception:
        head = b""
    try:
        f.seek(0)
    except Exception:
        pass
    return head or b""

def content_reject_msg(real: str, claimed: str) -> str:
    """真实格式与扩展名不符时的提示; 文件没有扩展名时单独说明(否则会显示成『.』)"""
    if not claimed:
        return ("这个文件没有扩展名，无法确认它是什么格式。"
                "请用相应软件另存/导出成正常格式（例如 .pdf、.docx、.jpg）后再上传。")
    return (f"你上传的文件的真实文件格式是『.{real}』，而不是『.{claimed}』，"
            "手动修改文件扩展名是无效的，请检测文件格式")

def read_upload_tail(f, n: int = 2048) -> bytes:
    """读取文件尾部(DMG/VHD 等签名在尾部), 读完复位"""
    try:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - n))
        data = f.read(n)
        f.seek(0)
        return data or b""
    except Exception:
        try:
            f.seek(0)
        except Exception:
            pass
        return b""

def mime_to_format(mime: str):
    """libmagic MIME -> (真实扩展名, 允许的扩展名集合)"""
    mime = (mime or "").split(";")[0].strip().lower()
    if not mime or mime in ("application/octet-stream", "binary/octet-stream"):
        return None
    if mime in ("inode/x-empty", "application/x-empty"):
        return ("txt", TEXT_EXTS)
    if mime in ("application/zip", "application/x-zip-compressed", "application/x-zip"):
        return ("zip", FAMILY_ALIASES["zip"])
    if mime in ("application/x-ole-storage", "application/cdfv2", "application/cdfv2-corrupt"):
        return None
    if mime.startswith("text/"):
        if mime == "text/html":
            return ("html", {"html", "htm"})
        if mime == "text/xml":
            return ("xml", FAMILY_ALIASES["xml"])
        if mime == "text/calendar":
            return ("ics", {"ics"})
        if mime == "text/vcard":
            return ("vcf", {"vcf"})
        ext = MIME_EXT.get(mime)
        if not ext:
            g = mimetypes.guess_extension(mime, strict=False)
            ext = g.lstrip(".") if g else "txt"
        ext = EXT_CANON.get(ext, ext)
        if ext in TEXT_EXTS:
            return (ext, TEXT_EXTS)
        return (ext, FAMILY_ALIASES.get(ext, {ext}))
    ext = MIME_EXT.get(mime)
    if not ext:
        g = mimetypes.guess_extension(mime, strict=False)
        ext = g.lstrip(".") if g else ""
    if not ext:
        return None
    ext = EXT_CANON.get(ext, ext)
    return (ext, FAMILY_ALIASES.get(ext, {ext}))

def _utf16_without_bom(b: bytes) -> bool:
    """无 BOM 的 UTF-16 文本探测: 按 UTF-16 解码后基本全是可打印字符才算。
    只用来兜住「没有 BOM 的 UTF-16 记事本文件」, 随机二进制解出来大多不可打印, 会被否掉。"""
    if len(b) < 4 or len(b) % 2:
        return False
    for enc in ("utf-16-le", "utf-16-be"):
        try:
            s = b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        s = s.replace("\ufeff", "")
        if not s:
            continue
        good = sum(1 for ch in s if ch.isprintable() or ch.isspace())
        if good / len(s) >= 0.97:
            return True
    return False

def _looks_text(head: bytes) -> bool:
    b = (head or b"")[:8192]
    if not b:
        return True
    if b.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    if b"\x00" in b:
        return _utf16_without_bom(b)
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        try:
            b.decode("gbk")
            return True
        except UnicodeDecodeError:
            return False

def classify_text(head: bytes) -> str:
    low = (head or b"")[:4096].lstrip().lower()
    if b"<fictionbook" in low:
        return "fb2"
    if b"<collada" in low:
        return "dae"
    if b"<svg" in low:
        return "svg"
    if b"<?xml" in low:
        return "xml"
    if b"<!doctype html" in low or b"<html" in low:
        return "html"
    if b"begin:vcard" in low:
        return "vcf"
    if b"begin:vcalendar" in low:
        return "ics"
    if b"[internetshortcut]" in low:
        return "url"
    if b"[desktop entry]" in low:
        return "desktop"
    if b"d8:announce" in low or b"d4:info" in low:
        return "torrent"
    if b"iso-10303-21" in low:
        return "step"
    if b"webvtt" in low:
        return "vtt"
    if low.startswith(b"from "):
        return "mbox"
    if low.startswith(b"{\\rtf"):
        return "rtf"
    if b"section" in low and b"header" in low and b"0" in low[:8]:
        return "dxf"
    return "txt"

def detect_zip(f):
    """ZIP 容器细分: docx/xlsx/pptx/odt/ods/odp/epub/cbz/pages/..."""
    names = set()
    mimetype = ""
    try:
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            names = set(z.namelist())
            if "mimetype" in names:
                try:
                    mimetype = z.read("mimetype")[:120].decode("ascii", "ignore").strip().lower()
                except Exception:
                    mimetype = ""
    except Exception:
        names = set()
    finally:
        try:
            f.seek(0)
        except Exception:
            pass
    n = [x.lower() for x in names]
    if mimetype == "application/epub+zip":
        return ("epub", {"epub"})
    if mimetype == "application/vnd.oasis.opendocument.text":
        return ("odt", {"odt"})
    if mimetype == "application/vnd.oasis.opendocument.spreadsheet":
        return ("ods", {"ods"})
    if mimetype == "application/vnd.oasis.opendocument.presentation":
        return ("odp", {"odp"})
    if any(x.startswith("word/") for x in n) or "word/document.xml" in n:
        return ("docx", {"docx"})
    if any(x.startswith("xl/") for x in n):
        return ("xlsx", {"xlsx"})
    if any(x.startswith("ppt/") for x in n):
        return ("pptx", {"pptx"})
    if any(x.startswith("index/tables/") for x in n):
        return ("numbers", {"numbers", "zip"})
    if any(x.startswith("index/slide") for x in n):
        return ("key", {"key"})
    if "index/document.iwa" in n:
        return ("pages", {"pages", "zip"})
    if "document.json" in n and "meta.json" in n:
        return ("sketch", {"sketch", "zip"})
    if "manifest" in n and any(x.startswith("resources/") for x in n):
        return ("xd", {"xd", "zip"})
    if "androidmanifest.xml" in n:
        return ("apk", {"apk"})
    if "bundleconfig.pb" in n:
        return ("aab", {"aab"})
    if any(x.startswith("payload/") for x in n):
        return ("ipa", {"ipa"})
    if "meta-inf/manifest.mf" in n and any(x.endswith(".class") for x in n):
        return ("jar", {"jar"})
    if "meta-inf/container.xml" in n or any(x.startswith("oebps/") for x in n):
        return ("epub", {"epub"})
    img = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff")
    if n and all(x.endswith(img) for x in n):
        return ("cbz", {"cbz", "zip"})
    return ("zip", FAMILY_ALIASES["zip"])

def detect_ole(head: bytes, tail: bytes):
    data = (head or b"") + (tail or b"")
    if b"WordDocument" in data:
        return ("doc", {"doc", "wps"})
    if b"Workbook" in data or b"Book" in data:
        return ("xls", {"xls", "et"})
    if b"PowerPoint Document" in data:
        return ("ppt", {"ppt", "dps"})
    if b"__substg1.0_" in data or b"Outlook" in data:
        return ("msg", {"msg"})
    return ("doc", {"doc", "xls", "ppt", "wps", "et", "dps", "msg", "msi"})

def detect_ftyp(head: bytes):
    brand = (head or b"")[8:12]
    if brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
        return ("heic", {"heic", "heif"})
    if brand in (b"avif", b"avis"):
        return ("avif", {"avif"})
    if brand == b"M4A ":
        return ("m4a", _FTYP)
    if brand in (b"3gp4", b"3gp5", b"3gp6", b"3gs6", b"3gs7"):
        return ("3gp", _FTYP)
    if brand == b"qt  ":
        return ("mov", _FTYP)
    return ("mp4", _FTYP)

def detect_riff(head: bytes):
    typ = (head or b"")[8:12]
    if typ == b"WEBP":
        return ("webp", {"webp"})
    if typ == b"WAVE":
        return ("wav", {"wav"})
    if typ == b"AVI ":
        return ("avi", {"avi"})
    if (head or b"")[8:11] == b"CDR":
        return ("cdr", {"cdr"})
    return ("riff", {"avi", "wav", "webp", "cdr"})

def detect_format(f, head: bytes, tail: bytes):
    if (head or b"")[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return detect_zip(f)
    if (head or b"").startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return detect_ole(head, tail)
    if b"%PDF-" in (head or b"")[:1024]:
        return ("pdf", {"pdf", "ai"})
    if (head or b"").startswith(b"!BDN"):
        return ("pst", {"pst", "ost"})
    if (head or b"")[:2] == b"BM" and len(head) >= 14 and head[6:10] == b"\x00\x00\x00\x00":
        return ("bmp", {"bmp"})
    if (head or b"").startswith(b"MSCF"):
        return ("cab", {"cab"})
    if (head or b"")[4:8] == b"ftyp":
        return detect_ftyp(head)
    if (head or b"")[:4] == b"RIFF":
        return detect_riff(head)
    if (head or b"")[:4] in (b"II*\x00", b"MM\x00*"):
        return ("tif", _TIFF)
    if len(head or b"") >= 377 and head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47:
        return ("ts", {"ts", "mts"})
    if _libmagic:
        try:
            got = mime_to_format(_libmagic.from_buffer(head, mime=True))
            if got:
                return got
        except Exception:
            pass
    for ext, rules in MAGIC_RULES.items():
        if any((head or b"")[off:off + len(sig)] == sig for off, sig in rules):
            e = EXT_CANON.get(ext, ext)
            return (e, FAMILY_ALIASES.get(e, {e}))
    if b"koly" in (tail or b""):
        return ("dmg", {"dmg"})
    if b"conectix" in (tail or b""):
        return ("vhd", {"vhd"})
    if _looks_text(head):
        real = classify_text(head)
        return (real, TEXT_EXTS if real == "txt" else FAMILY_ALIASES.get(real, {real}))
    return ("bin", OPAQUE_EXTS)

def validate_content(f, claimed: str):
    """返回 (是否匹配, 真实扩展名)"""
    claimed = (claimed or "").lower()
    head = read_upload_head(f, 1048576)
    tail = read_upload_tail(f, 2048)
    real, family = detect_format(f, head, tail)
    if real == "bin":
        return (claimed in OPAQUE_EXTS, "bin")
    return (claimed in family, real)


def tpl_for(folder: str) -> str:
    """该文件夹实际生效的模板: 文件夹专属 > 全局默认"""
    folder = (folder or "").strip()
    if folder:
        t = load_folder_tpls().get(folder, "").strip()
        if t:
            return t
    return load_config()["template"]

def folder_of_path(p: str) -> str:
    """文件路径所属的文件夹名; 在 uploads 根目录则返回 ''"""
    d = os.path.abspath(os.path.dirname(p or ""))
    if d == os.path.abspath(UPLOAD_DIR):
        return ""
    return os.path.basename(d)

def _norm(s: str) -> str:
    """匹配用归一化: 去掉所有空白"""
    return re.sub(r"\s+", "", s or "")

def name_candidate(fn: str) -> str:
    """从文件名提取姓名候选。
    文件命名规范: 学号(纯数字)开头 + 姓名, 分隔符表达不限:
      20260000000001张三 / 20260000000001 张三 / 20260000000001+张三 /
      20260000000001_张三 / 20260000000001  张三 ...
    兼容 (1) 重命名后缀; 无学号前缀时原样返回。"""
    stem = os.path.splitext(fn or "")[0]
    stem = re.sub(r"\(\s*\d+\s*\)$", "", stem).strip()
    m = re.match(r"^\d+[\s_+＋\-—–－:：.．|｜/\\]*", stem)
    if m:
        stem = stem[m.end():]
    return stem.strip()

def identify(fn: str, pairs):
    """从文件名识别同学, 返回 ((姓名, 学号) or None, 原因)。
    按可靠性依次尝试(只认名单里有学号的人):
      ① 文件名里出现名单中的学号(连续 ≥8 位数字) —— 最可靠, 不受姓名相似的干扰
      ② 文件名包含名单姓名(唯一命中; 多个命中时取最长姓名, 避免「张三/张三四」这类包含关系错配)
      ③ 旧规则兜底: 剥离开头学号后的剩余部分当姓名, 与名单精确比对
    返回原因: ok-id / ok-name / ok-old / ambiguous / unknown / noid"""
    if not pairs:
        return None, "noid"
    sid2name = {s: n for n, s in pairs if s}
    if not sid2name:
        return None, "noid"
    stem = os.path.splitext(fn or "")[0]
    stem = re.sub(r"\(\s*\d+\s*\)$", "", stem).strip()
    # ① 学号
    for m in re.finditer(r"\d{8,}", stem):
        nm = sid2name.get(m.group(0))
        if nm:
            return (nm, m.group(0)), "ok-id"
    # ② 姓名(最长优先)
    nf = _norm(stem)
    hits = [(n, s) for n, s in pairs if s and _norm(n) and _norm(n) in nf]
    if hits:
        mx = max(len(_norm(n)) for n, _ in hits)
        top = [(n, s) for n, s in hits if len(_norm(n)) == mx]
        if len(top) == 1:
            return top[0], "ok-name"
        return None, "ambiguous"
    # ③ 旧规则兜底
    cand = _norm(name_candidate(fn))
    if cand:
        hit = [(n, s) for n, s in pairs if s and _norm(n) == cand]
        if len(hit) == 1:
            return hit[0], "ok-old"
    return None, "unknown"

def _xlsx_col(n: int) -> str:
    """0-based 列号 -> Excel 列字母"""
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _xlsx_cell(col: int, row: int, text: str = "", style: int = 0) -> str:
    """inlineStr 单元格, style 对应 styles.xml 的 cellXfs 下标"""
    ref = f"{_xlsx_col(col)}{row}"
    esc = (html.escape(str(text), quote=True)
           .replace("\r", "&#13;").replace("\n", "&#10;"))
    return (f'<c r="{ref}" s="{style}" t="inlineStr">'
            f'<is><t xml:space="preserve">{esc}</t></is></c>')


def build_xlsx(rows: list) -> bytes:
    """纯标准库生成带样式的单 sheet xlsx。
    rows: [(文本列表, 行类型)] —— 行类型: title/group_miss/group_ok/header/data。
    不依赖 openpyxl, 本地和服务器都能用。"""
    sheet_rows = []
    merges = []
    NC = 3  # 三列: 姓名/学号/提交情况
    ri = 0
    for item in rows:
        if isinstance(item, tuple):
            vals, kind = item
        else:
            vals, kind = item, "data"
        ri += 1
        if kind == "title":
            style = 1       # 大标题: 16号粗体居中
            ht = 34
        elif kind == "group_miss":
            style = 2       # 未交分组: 橙底粗体
            ht = 24
        elif kind == "group_ok":
            style = 3       # 已交分组: 绿底粗体
            ht = 24
        elif kind == "header":
            style = 4       # 列标题: 蓝底粗体居中
            ht = 24
        else:
            style = 0       # 数据: 普通+边框
            ht = 21
        # 分组标题占满整行 -> 合并单元格
        if kind in ("title", "group_miss", "group_ok"):
            merges.append(f'{_xlsx_col(0)}{ri}:{_xlsx_col(NC-1)}{ri}')
        cells = "".join(_xlsx_cell(ci, ri, val, style) for ci, val in enumerate(vals))
        sheet_rows.append(f'<row r="{ri}" ht="{ht}" customHeight="1">{cells}</row>')
    merge_xml = ""
    if merges:
        merge_xml = (f'<mergeCells count="{len(merges)}">'
                     + "".join(f'<mergeCell ref="{m}"/>' for m in merges)
                     + '</mergeCells>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0" showGridLines="0"/></sheetViews>'
             '<cols><col min="1" max="1" width="26" customWidth="1"/>'
             '<col min="2" max="2" width="22" customWidth="1"/>'
             '<col min="3" max="3" width="18" customWidth="1"/></cols>'
             '<sheetData>' + "".join(sheet_rows) + '</sheetData>'
             + merge_xml + '</worksheet>')
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="5">'
        '<font><sz val="11"/><color rgb="FF243049"/><name val="微软雅黑"/></font>'
        '<font><b/><sz val="16"/><color rgb="FFFFFFFF"/><name val="微软雅黑"/></font>'
        '<font><b/><sz val="12"/><color rgb="FF8A4B00"/><name val="微软雅黑"/></font>'
        '<font><b/><sz val="12"/><color rgb="FF1E6B3A"/><name val="微软雅黑"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="微软雅黑"/></font>'
        '</fonts>'
        '<fills count="6">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF3B5998"/><bgColor indexed="64"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFFE0B2"/><bgColor indexed="64"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFC8E6C9"/><bgColor indexed="64"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF5B7FC7"/><bgColor indexed="64"/></patternFill></fill>'
        '</fills>'
        '<borders count="3">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFD0D7E2"/></left>'
        '<right style="thin"><color rgb="FFD0D7E2"/></right>'
        '<top style="thin"><color rgb="FFD0D7E2"/></top>'
        '<bottom style="thin"><color rgb="FFD0D7E2"/></bottom><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFFFFFFF"/></left>'
        '<right style="thin"><color rgb="FFFFFFFF"/></right>'
        '<top style="thin"><color rgb="FFFFFFFF"/></top>'
        '<bottom style="thin"><color rgb="FFFFFFFF"/></bottom><diagonal/></border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="5">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="2" fillId="3" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="4" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="4" fillId="5" borderId="2" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '</styleSheet>')
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="收集情况" sheetId="1" r:id="rId1"/></sheets></workbook>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/styles.xml", styles)
    return buf.getvalue()


def match_roster(roster, files, pairs=None):
    """核对用匹配: 按 identify 认人, 认不出再退回「文件名含姓名」兜底。
    返回 (submitted: {姓名: [文件名...]}, matched_fns: set, unknown: [(rel,fn)...])"""
    pairs = pairs if pairs is not None else [(n, "") for n in roster]
    submitted, matched = {}, set()
    for rel, fn, p, mt, sz in files:
        who, _why = identify(fn, pairs)
        name = who[0] if who else ""
        if not name:
            nf = _norm(fn)
            cands = [n for n in roster if _norm(n) and _norm(n) in nf]
            if len(cands) == 1:
                name = cands[0]
            elif cands:
                mx = max(len(_norm(n)) for n in cands)
                top = [n for n in cands if len(_norm(n)) == mx]
                name = top[0] if len(top) == 1 else ""
        if name and name in roster:
            submitted.setdefault(name, []).append(fn)
            matched.add(fn)
    unknown = [(rel, fn) for rel, fn, p, mt, sz in files if fn not in matched]
    return submitted, matched, unknown

def recognize_student(fn: str, pairs):
    """从文件名识别同学: 返回 ((姓名, 学号) or None, 原因)。
    与核对功能同源(共用 identify): 学号优先 → 姓名最长匹配 → 旧规则兜底。"""
    return identify(fn, pairs)

def identity_of(fn: str, pairs, chosen: str = ""):
    """上传人身份: 前端「你是谁？」确认的姓名优先, 否则按文件名识别。
    返回 (姓名, 学号) 或 None; 只认名单里带学号的人。"""
    if chosen:
        hit = [(n, s) for n, s in pairs if n == chosen and s]
        if len(hit) == 1:
            return hit[0]
    who, _why = recognize_student(fn, pairs)
    return who

def canonical_stem(fn: str, folder: str, pairs, chosen: str = "") -> str:
    """按模板把文件名格式化后的主名(不含扩展名), 用于「先格式化再比较」。
    识别不出身份时退回规范化后的原始主名(去 (n)、统一空白/大小写)。"""
    def plain(s):
        s = re.sub(r"\(\s*\d+\s*\)\s*$", "", s or "").strip().lower()
        return re.sub(r"\s+", " ", s)
    stem = os.path.splitext(fn or "")[0].strip()
    who = identity_of(fn, pairs, chosen)
    if not who:
        return plain(stem)
    rname, sid = who
    try:
        return plain(render_template(tpl_for(folder), rname, sid, stem,
                                     class_of(rname)))
    except Exception:
        return plain(stem)

def student_files_in(target_dir: str, fn: str, pairs, chosen: str = ""):
    """target_dir 内与本次上传属于同一上传人的所有文件路径。
    优先按身份比较; 没有身份时按「格式化后的文件名」比较。"""
    who = identity_of(fn, pairs, chosen)
    folder = ("" if os.path.abspath(target_dir) == os.path.abspath(UPLOAD_DIR)
              else os.path.basename(target_dir))
    key = canonical_stem(fn, folder, pairs, chosen)
    out = []
    if not os.path.isdir(target_dir):
        return out
    for f in os.listdir(target_dir):
        fp = os.path.join(target_dir, f)
        if not os.path.isfile(fp):
            continue
        w2, _why = recognize_student(f, pairs)
        if who and w2 == who:
            out.append(fp)
            continue
        if key and canonical_stem(f, folder, pairs) == key:
            out.append(fp)
    return out

def normalize_plan(name: str, pairs, cur_path: str, folder: str = None,
                   chosen: str = ""):
    """按生效模板(文件夹专属 > 全局)计算规范文件名。
    识别顺序: ①前端已确认的身份(chosen, 学生在「你是谁？」里选的) 优先 —— 这是本人
    明确声明过的身份, 用来兜底「文件名乱七八糟」和「选错人后改主意」两种情况;
    ②文件名识别(identify: 学号优先, 其次姓名最长匹配)。
    folder 为 None 时从 cur_path 推断。
    返回 (新文件名 or None, 原因):
      None+'off'      管理端关闭了自动规范化
      None+'canonical' 已是模板渲染出的形式(含 (n) 变体), 不动
      None+'unknown'   没识别出是谁
      None+'ambiguous' 命中多个姓名(如小组作业), 不猜
      None+'noid'      名单里没有学号
      新名+'ok'        建议改名为新名
    注意: 学号一律取名单里的(不信文件名里的), 文件名学号写错也能纠正。"""
    cfg = load_config()
    if not (cfg.get("normalize") and cfg.get("recognize")):
        return None, "off"
    if not any(sid for _, sid in pairs):
        return None, "noid"
    who, why = recognize_student(name, pairs)
    # 前端确认过的身份优先(只认名单里「有学号」的人)
    if chosen:
        hit = [(n, s) for n, s in pairs if n == chosen and s]
        if len(hit) == 1:
            who = hit[0]
    if not who:
        return None, why
    rname, sid = who
    if folder is None:
        folder = folder_of_path(cur_path)
    stem, ext = os.path.splitext(name)
    target = render_template(tpl_for(folder), rname, sid, stem,
                             class_of(rname)) + ext
    if target == name:
        return None, "canonical"
    # 目标名已存在(且不是自己)时加 (n) 序号, 绝不覆盖
    d = os.path.dirname(cur_path)
    if os.path.exists(os.path.join(d, target)) and \
       os.path.abspath(os.path.join(d, target)) != os.path.abspath(cur_path):
        cstem, cext = os.path.splitext(target)
        n = 1
        while True:
            trial = f"{cstem}({n}){cext}"
            tp = os.path.join(d, trial)
            if not os.path.exists(tp) or os.path.abspath(tp) == os.path.abspath(cur_path):
                target = trial
                break
            n += 1
    if target == name:
        return None, "canonical"
    return target, "ok"

def auto_normalize(target_dir: str, name: str, chosen: str = ""):
    """上传后自动规范化: 按该文件夹生效的模板把识别出身份的文件改成标准命名。
    chosen 是同学在「你是谁？」里确认的姓名, 用来兜底文件名认不出人的情况。
    管理端关闭 / 认不出是谁 / 名单无学号时原样返回。"""
    pairs = load_roster_pairs()
    folder = ("" if os.path.abspath(target_dir) == os.path.abspath(UPLOAD_DIR)
              else os.path.basename(target_dir))
    new, why = normalize_plan(name, pairs, os.path.join(target_dir, name),
                              folder, chosen)
    if new:
        os.rename(os.path.join(target_dir, name), os.path.join(target_dir, new))
        return new
    return name

def _admin_session() -> str:
    """登录凭证: 用管理令牌派生的 HMAC, Cookie 里不放明文令牌, 重启也不会失效"""
    return hmac.new(ADMIN_TOKEN.encode("utf-8"), b"homework-admin-session",
                    hashlib.sha256).hexdigest()

def is_admin():
    """只认 HttpOnly Cookie; 全站不接收任何明文 token 参数或请求头。"""
    cv = request.cookies.get("hw_admin", "")
    return bool(cv and hmac.compare_digest(cv, _admin_session()))

def safe_name(name: str) -> str:
    name = os.path.basename(name or "file")
    name = name.replace("/", "").replace("\\", "")
    return name or "file"

def fmt_sz(sz: int) -> str:
    if sz >= 1024 * 1024:
        return f"{sz / 1048576:.1f} MB"
    return f"{sz / 1024:.0f} KB"

def list_folders():
    """（带请求内缓存, 见 _req_cache）"""
    return _req_cache("folders", _read_folders)

def _read_folders():
    """自定义文件夹 = uploads/ 下一级子目录(根目录视为'未分类', 不在此列)"""
    return sorted(d for d in os.listdir(UPLOAD_DIR)
                  if os.path.isdir(os.path.join(UPLOAD_DIR, d))
                  and not d.startswith("."))

def default_folder() -> str:
    """管理页默认展示的文件夹: 最近有变动的那个(通常就是当前这次作业)"""
    fs = list_folders()
    if not fs:
        return "all"
    def _mt(d):
        try:
            return os.path.getmtime(os.path.join(UPLOAD_DIR, d))
        except OSError:
            return 0
    return max(fs, key=_mt)

def load_folder_meta():
    """（带请求内缓存, 见 _req_cache）"""
    return _req_cache("meta", _read_folder_meta)

def _read_folder_meta() -> dict:
    """{文件夹名: 'YYYY-MM'}; 建文件夹时写入, 之后不随内部文件增删变化"""
    try:
        data = json.load(open(FOLDER_META_FILE, encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v).strip()[:7] for k, v in data.items()
                    if str(v).strip()}
    except (OSError, ValueError):
        pass
    return {}

def save_folder_meta(d: dict):
    """原子写入"""
    _req_cache_clear()
    tmp = FOLDER_META_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, FOLDER_META_FILE)

def set_folder_meta(name: str, ym: str = ""):
    """记录文件夹的创建年月(默认当前年月)"""
    d = load_folder_meta()
    d[name] = (ym or time.strftime("%Y-%m"))[:7]
    save_folder_meta(d)

def drop_folder_meta(name: str):
    _req_cache_clear()
    d = load_folder_meta()
    if d.pop(name, None) is not None:
        save_folder_meta(d)

def rename_folder_meta(old: str, new: str):
    """文件夹改名时把记录一起搬过去"""
    _req_cache_clear()
    d = load_folder_meta()
    if old in d:
        d[new] = d.pop(old)
        save_folder_meta(d)

def move_folder_rules(old: str, new: str):
    """文件夹改名时, 命名模板/截止时间/格式限制一起搬过去"""
    _req_cache_clear()
    tpls = load_folder_tpls()
    if old in tpls:
        tpls[new] = tpls.pop(old)
        save_folder_tpls(tpls)
    dls = load_folder_deadlines()
    if old in dls:
        dls[new] = dls.pop(old)
        save_folder_deadlines(dls)
    exts = load_folder_exts()
    if old in exts:
        exts[new] = exts.pop(old)
        save_folder_exts(exts)

def drop_folder_rules(name: str):
    """删除文件夹时, 清掉它的命名模板/截止时间/格式限制"""
    _req_cache_clear()
    tpls = load_folder_tpls()
    if name in tpls:
        tpls.pop(name)
        save_folder_tpls(tpls)
    dls = load_folder_deadlines()
    if name in dls:
        dls.pop(name)
        save_folder_deadlines(dls)
    exts = load_folder_exts()
    if name in exts:
        exts.pop(name)
        save_folder_exts(exts)

def folder_ym(name: str) -> str:
    """文件夹所属年月 'YYYY-MM'。
    只认建夹时写入的记录(见 .folder_meta.json)。没有记录时(老数据/外部拷贝进来的目录)
    用文件系统时间推算一次并立即固化写盘, 之后永远按记录走——不再从文件夹名里猜日期,
    也不会因为往里加/删文件而漂移。"""
    name = name or ""
    meta = load_folder_meta()
    rec = meta.get(name)
    if rec:
        return rec
    p = os.path.join(UPLOAD_DIR, name)
    try:
        st = os.stat(p)
    except OSError:
        return ""
    ts = getattr(st, "st_birthtime", 0) or 0
    if not ts or ts > time.time() + 86400:   # 无创建时间 or 明显异常
        ts = st.st_mtime
    try:
        ym = time.strftime("%Y-%m", time.localtime(ts))
    except (ValueError, OSError):
        return ""
    try:
        meta[name] = ym
        save_folder_meta(meta)               # 固化成记录, 以后不再变
    except OSError:
        pass
    return ym

def iter_all_files():
    """扫描全部文件 [(rel, fn, path, mtime, size)]; rel='' 表示未分类(根目录)。
    跳过以 . 开头的隐藏文件(.DS_Store / Thumbs.db 之类系统垃圾), 免得混进列表和核对。"""
    out = []
    for fn in sorted(os.listdir(UPLOAD_DIR)):
        p = os.path.join(UPLOAD_DIR, fn)
        if os.path.isfile(p) and not fn.startswith("."):
            mt = os.path.getmtime(p)
            out.append(("", fn, p, mt, os.path.getsize(p)))
    for d in list_folders():
        dd = os.path.join(UPLOAD_DIR, d)
        for fn in sorted(os.listdir(dd)):
            p = os.path.join(dd, fn)
            if os.path.isfile(p) and not fn.startswith("."):
                mt = os.path.getmtime(p)
                out.append((d, fn, p, mt, os.path.getsize(p)))
    return out

def norm_folder(raw: str) -> str:
    """校验文件夹筛选参数: 'all' / '__root__' / 已存在的文件夹名; 非法回退 'all'"""
    raw = (raw or "all").strip()
    if raw in ("all", "__root__"):
        return raw
    if raw in list_folders():
        return raw
    return "all"

def match_folder(rel: str, folder: str) -> bool:
    if folder == "all":
        return True
    if folder == "__root__":
        return rel == ""
    return rel == folder

def no_store(resp: Response) -> Response:
    resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp

# ---------- 共享设计系统 ----------
GLASS_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{min-height:100vh;font-family:system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
 background:linear-gradient(160deg,#dce9fb 0%,#e9e4fb 45%,#d8f0f7 100%);
 background-attachment:fixed;color:#243049;position:relative;overflow-x:hidden}
.orb{position:fixed;border-radius:50%;filter:blur(70px);opacity:.55;z-index:0;pointer-events:none}
/* 背景纹路: 校徽线稿, 由 GLASS_CSS 统一提供, 所有页面生效; z-index:0 位于内容之下 */
body::before{content:'';position:fixed;inset:0;z-index:0;pointer-events:none;
 background-image:url(/pattern.svg);background-size:270px 270px;background-repeat:repeat;
 opacity:.075;
 -webkit-mask-image:linear-gradient(180deg,transparent 0,rgba(0,0,0,.3) 7%,#000 18%,#000 82%,rgba(0,0,0,.3) 93%,transparent 100%);
 mask-image:linear-gradient(180deg,transparent 0,rgba(0,0,0,.3) 7%,#000 18%,#000 82%,rgba(0,0,0,.3) 93%,transparent 100%)}
@media(max-width:640px){body::before{background-size:205px 205px;opacity:.065}}
.orb.a{width:340px;height:340px;background:#8ab4ff;top:-90px;left:-90px}
.orb.b{width:300px;height:300px;background:#c39bff;bottom:-80px;right:-70px}
.orb.c{width:230px;height:230px;background:#7fe3ff;top:38%;right:10%}

.glass{background:rgba(255,255,255,.55);
 backdrop-filter:blur(18px) saturate(180%);-webkit-backdrop-filter:blur(18px) saturate(180%);
 border:1px solid rgba(255,255,255,.72);border-radius:20px;
 box-shadow:0 8px 32px rgba(31,45,80,.14), inset 0 1px 0 rgba(255,255,255,.75)}
input[type=date],select{font-family:inherit;font-size:15px;padding:10px 12px;border-radius:12px;
 border:1px solid rgba(255,255,255,.8);background:rgba(255,255,255,.6);color:#243049;outline:none;
 box-shadow:inset 0 2px 6px rgba(31,45,80,.06);transition:.2s}
input[type=date]:focus,select:focus{border-color:rgba(90,124,255,.8);box-shadow:0 0 0 3px rgba(90,124,255,.15)}
.svgico{width:1em;height:1em;display:inline-block;vertical-align:-.16em;flex-shrink:0}
.btn{display:inline-flex;align-items:center;gap:6px;font-size:14px;font-weight:600;padding:9px 16px;
 border-radius:12px;cursor:pointer;text-decoration:none;color:#3a5bcc;font-family:inherit;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.55);
 box-shadow:0 3px 10px rgba(31,45,80,.10), inset 0 1px 0 rgba(255,255,255,.8);transition:.2s}
.btn:hover{background:rgba(255,255,255,.85);transform:translateY(-1px);
 box-shadow:0 6px 16px rgba(31,45,80,.16), inset 0 1px 0 #fff}
.btn:active{transform:translateY(1px)}
.btn.danger{color:#c0392b;background:rgba(255,120,100,.10);border-color:rgba(255,120,100,.35);
 box-shadow:0 3px 10px rgba(200,60,40,.10), inset 0 1px 0 rgba(255,255,255,.5)}
.btn.danger:hover{background:rgba(255,120,100,.2);box-shadow:0 6px 16px rgba(200,60,40,.2)}
.btn.mini{font-size:13px;padding:7px 13px}
.cta{display:inline-block;border:none;cursor:pointer;font-family:inherit;font-size:16px;font-weight:700;
 color:#fff;letter-spacing:1px;padding:14px 26px;border-radius:14px;text-decoration:none;
 background:linear-gradient(135deg,#4f7cff,#7a5cff);
 box-shadow:0 10px 24px rgba(79,104,255,.35), inset 0 1px 0 rgba(255,255,255,.45);
 transition:.2s;position:relative;overflow:hidden}
.cta:hover{transform:translateY(-2px);box-shadow:0 14px 30px rgba(79,104,255,.42)}
.cta:active{transform:translateY(1px);box-shadow:0 5px 14px rgba(79,104,255,.35)}
.cta::after{content:"";position:absolute;top:0;left:-60%;width:40%;height:100%;
 background:linear-gradient(100deg,transparent,rgba(255,255,255,.35),transparent);
 animation:shine 3.2s infinite}
@keyframes shine{0%{left:-60%}55%{left:130%}100%{left:130%}}
.pill{font-size:13px;font-weight:600;color:#3a5bcc;padding:6px 14px;border-radius:99px;
 background:rgba(255,255,255,.55);border:1px solid rgba(255,255,255,.8);
 box-shadow:0 3px 10px rgba(31,45,80,.08), inset 0 1px 0 rgba(255,255,255,.7)}
.pill.date{color:#7a4bcc}
.pill.folder{color:#1f6f8b}
@media(max-width:600px){
 /* 安卓 WebView(X5等) 对 backdrop-filter+fixed 渲染有鬼影: 移动端降级为实底卡片 */
 .orb{display:none!important}
 .glass{background:rgba(255,255,255,.93);
  backdrop-filter:none;-webkit-backdrop-filter:none;
  box-shadow:0 4px 16px rgba(31,45,80,.12)}
 input[type=date],select{font-size:15px;padding:11px 12px}
 .btn{font-size:14px;padding:10px 14px}
 .cta{font-size:15px;padding:13px 20px}
}
"""

# ---------- 同学上传页 ----------
INDEX_TPL = ("<!doctype html><html lang=zh><meta charset=utf-8>\n"
"<meta name=viewport content=\"width=device-width,initial-scale=1\">\n"
"<title>作业提交</title><style>" + GLASS_CSS + """
body{display:flex;flex-direction:column;align-items:center;justify-content:flex-start;
 padding:0;min-height:100vh}
.wrap{position:relative;z-index:1;width:100%;box-sizing:border-box;padding:0 20px;
 margin:auto 0;   /* auto 上下: 内容不满屏时垂直居中, 满屏时自动退回 0 */
 max-width:clamp(540px,62vw,680px)}   /* 手机 540 封顶, 宽屏自动放宽到 680, 不用媒体查询 */
/* 页头: 校徽+班级一行, 下面一条极浅的分隔线, 线下方是管理员/你是谁两个按钮 */
.sitehead{position:relative;z-index:2;width:100%;box-sizing:border-box;display:flex;
 align-items:center;justify-content:space-between;gap:16px;padding:14px 22px 11px}
.sitelink{display:flex;align-items:center;flex:0 0 auto;text-decoration:none;
 .sitetitle{font-size:19px;font-weight:800;letter-spacing:.5px;color:#2b3a67}
 border-radius:8px;transition:opacity .18s,transform .18s}
.sitelink:hover{opacity:.78;transform:translateY(-1px)}
.sitelink picture{display:flex;align-items:center}
.sitelogo{height:58px;width:auto;display:block;filter:contrast(1.06) saturate(1.04)}
.sitecls{flex:0 0 auto;font-size:13.5px;font-weight:700;letter-spacing:.6px;color:#4a5b78;
 white-space:nowrap;padding:6px 13px;border-radius:99px;
 background:rgba(255,255,255,.55);border:1px solid rgba(255,255,255,.8)}
/* 分隔线: 两端渐隐, 只有 1px, 不构成色块 */
.siterule{width:100%;height:1px;border:0;
 background:linear-gradient(90deg,rgba(122,138,163,0) 0%,rgba(122,138,163,.26) 12%,
  rgba(122,138,163,.26) 88%,rgba(122,138,163,0) 100%)}
.siteacts{width:100%;box-sizing:border-box;display:flex;align-items:center;
 justify-content:space-between;gap:10px;padding:11px 22px 0}
.siteacts .admbtn,.siteacts .whoami{position:static;top:auto;left:auto;right:auto;z-index:1;flex:0 0 auto}
@media(max-width:800px){
 .sitehead{padding:11px 14px 9px;gap:10px}
 .sitelogo{height:42px}
 .sitecls{font-size:12px;padding:5px 10px;letter-spacing:.2px}
 .siteacts{padding:9px 14px 0}
 .siteacts .admbtn,.siteacts .whoami{padding:6px 11px;font-size:12px}
}
h1{font-size:clamp(30px,3.4vw,38px);font-weight:800;text-align:center;margin-bottom:8px;
 background:linear-gradient(120deg,#2b3a67,#5b4b9e 55%,#1f6f8b);
 -webkit-background-clip:text;background-clip:text;color:transparent;
 filter:drop-shadow(0 2px 10px rgba(90,110,255,.25))}
.sub{text-align:center;color:#5a6a81;font-size:clamp(14px,1.35vw,15px);margin-bottom:18px}
.tool{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:13px 16px;margin-bottom:14px}
.tool label{font-size:13px;color:#5a6a81;font-weight:600}
.tool select{flex:1;min-width:110px;padding:9px 10px;font-size:14px}
.tsel{display:flex;align-items:center;gap:8px;flex:1 1 240px;min-width:0}
.tsel label{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.tsel select{min-width:0}
.tsel-ym{flex:0 0 auto}
.tsel-ym select{flex:0 0 auto;min-width:86px;width:auto}
.ymhint{display:none;font-size:12.5px;color:#8a97ab;margin:-6px 2px 12px}
.ymhint.show{display:block}
.dlhint{display:none;align-items:center;gap:5px;font-size:12.5px;font-weight:600;
 color:#9a5b00;background:rgba(255,193,79,.18);border:1px solid rgba(224,150,40,.30);
 padding:4px 10px;border-radius:99px;white-space:nowrap}
.dlhint.show{display:inline-flex}
.dlhint.closed{color:#b42318;background:rgba(255,90,80,.14);border-color:rgba(200,50,40,.28)}
.sitefoot{margin-top:28px;padding:15px 0 8px;border-top:1px solid rgba(122,138,163,.22);
text-align:center;font-size:12px;line-height:1.95;color:#8a97ab;letter-spacing:.2px}
.sitefoot .sfrow{display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:7px}
.sitefoot .sfrow+.sfrow{margin-top:3px}
.sitefoot a{color:inherit;text-decoration:none;border-bottom:1px solid transparent;transition:color .18s,border-color .18s}
.sitefoot a:hover{color:#5a6a81;border-bottom-color:rgba(90,106,129,.45)}
.beianpol{display:inline-flex;align-items:center;gap:3px}
.beianico{width:15px;height:16px;display:block;flex:0 0 auto}
@media(max-width:600px){.beiansep{display:none}}   /* 窄屏两号各占一行, 不留下孤立的点 */
@media(max-width:600px){.sitefoot{font-size:11.5px;margin-top:22px;padding-top:12px}}
.drop{padding:38px 20px;text-align:center;cursor:pointer;transition:all .25s ease}
.drop:hover{transform:translateY(-2px)}
.drop.on{background:rgba(255,255,255,.72);transform:scale(1.02);
 border-color:rgba(90,124,255,.9);
 box-shadow:0 0 0 3px rgba(90,124,255,.18),0 14px 44px rgba(80,110,255,.28), inset 0 1px 0 #fff}
.ico{width:70px;height:70px;margin:0 auto 12px;border-radius:22px;
 display:flex;align-items:center;justify-content:center;font-size:32px;
 background:linear-gradient(145deg,rgba(255,255,255,.95),rgba(255,255,255,.45));
 border:1px solid rgba(255,255,255,.85);
 box-shadow:0 8px 20px rgba(31,45,80,.13), inset 0 1px 0 #fff}
.drop b{font-size:16px;color:#243049;display:block;margin-bottom:6px}
.drop small{color:#71809b;font-size:13px}
#pick{display:none}
.flist{display:none;max-height:300px;overflow-y:auto;padding:8px;margin-top:14px}
.flist::-webkit-scrollbar{width:8px}
.flist::-webkit-scrollbar-thumb{background:rgba(120,140,180,.35);border-radius:99px}
.fitem{padding:11px 13px;border-radius:12px;margin:6px;transition:.2s;
 background:rgba(255,255,255,.3);border:1px solid transparent}
.fitem.done{background:rgba(46,125,91,.08)}
.fitem.error{background:rgba(255,120,100,.08)}
.frow{display:flex;align-items:center;gap:8px}
.fnm2{font-weight:600;font-size:13.5px;word-break:break-all;flex:1;min-width:0}
.fsz2{color:#71809b;font-size:12px;flex-shrink:0}
.fst{font-size:12.5px;font-weight:700;flex-shrink:0}
.fst.pending{color:#71809b}.fst.uploading{color:#3a5bcc}
.fst.done{color:#2e7d5b}.fst.error{color:#c0392b}
.fst.canceled{color:#b8860b}.fst.skipped{color:#8a97ab}
.canc{border:none;background:rgba(255,120,100,.15);color:#c0392b;border-radius:8px;
 padding:4px 10px;cursor:pointer;font-size:12px;font-weight:600;flex-shrink:0}
.canc:hover{background:rgba(255,120,100,.28)}
.ferr{font-size:12px;color:#c0392b;margin-top:5px}
.fbar{height:5px;border-radius:99px;background:rgba(120,140,180,.18);margin-top:8px;overflow:hidden}
.fbar>i{display:block;height:100%;width:0;border-radius:99px;
 background:linear-gradient(90deg,#4f7cff,#8a5cff);transition:width .15s}
.total{display:none;margin-top:14px;padding:13px 16px}
.trow{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.trow .lbl{font-size:13px;font-weight:700;color:#31405e}
.trow .cnt{margin-left:auto;font-size:12.5px;color:#5a6a81}
.tbar{height:8px;border-radius:99px;background:rgba(120,140,180,.18);overflow:hidden}
.tbar>i{display:block;height:100%;width:0;border-radius:99px;
 background:linear-gradient(90deg,#4f7cff,#8a5cff);transition:width .2s}
.acts{display:flex;gap:10px;margin-top:14px}
.acts .cta{flex:1;text-align:center}
.acts .btn{display:none;align-items:center;justify-content:center}
.acts .btn.show{display:inline-flex}
.msg{text-align:center;margin-top:14px;font-size:15px;min-height:22px;font-weight:600;color:#2e7d5b}
.msg.err{color:#c0392b}
.announce{padding:14px 18px;margin-bottom:14px;border-color:rgba(255,190,80,.55);
 background:rgba(255,247,235,.80)}
.announce .anrow{display:flex;align-items:center;gap:8px;margin-bottom:5px}
.announce .anico{font-size:18px}
.announce .antext{font-size:13px;font-weight:800;color:#8a6d1a;letter-spacing:1px}
.announce .antime{margin-left:8px;font-size:11.5px;font-weight:400;color:#b59a55}
.announce p{font-size:14px;color:#6b5a2a;line-height:1.8;white-space:pre-wrap;word-break:break-all}
.mask{position:fixed;inset:0;background:rgba(20,30,55,.45);display:none;
 align-items:center;justify-content:center;z-index:10;padding:20px}
.mask.on{display:flex}
.dlg{max-width:440px;width:100%;padding:22px;max-height:85vh;overflow-y:auto}
.dlg h3{font-size:17px;font-weight:800;color:#31405e;margin-bottom:10px}
.dtext{font-size:13.5px;color:#5a6a81;line-height:1.8;margin-bottom:10px}
.duplist{margin:10px 0}
.dupitem{font-size:13px;background:rgba(255,190,80,.10);border:1px solid rgba(255,190,80,.4);
 border-radius:10px;padding:8px 12px;margin:6px 0;word-break:break-all;color:#8a6d1a}
.dupitem small{color:#a08a5a}
.dlgbtns{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap}
.dlgbtns .cta,.dlgbtns .btn{flex:1;justify-content:center;text-align:center;min-width:120px}
@media(max-width:600px){
 body{padding:14px 10px}
 .wrap{max-width:100%}
 h1{font-size:26px}
 .acts{flex-wrap:wrap}
 .acts .cta{flex:1 1 100%}
 .acts .btn{flex:1}
}
/* 管理员入口(同学端左上角; 管理页内嵌上传页时由 __EMBED_CSS__ 隐藏) */
.admbtn{position:fixed;top:14px;left:14px;z-index:60;display:inline-flex;align-items:center;gap:6px;
 padding:7px 13px;border-radius:99px;font-family:inherit;font-size:12.5px;font-weight:700;
 color:#5a6a81;cursor:pointer;background:rgba(255,255,255,.62);
 border:1px solid rgba(255,255,255,.85);
 box-shadow:0 3px 10px rgba(31,45,80,.10), inset 0 1px 0 rgba(255,255,255,.75);
 backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);transition:.2s}
.admbtn:hover{color:#31405e;background:rgba(255,255,255,.88);transform:translateY(-1px)}
.admbtn .svgico{width:15px;height:15px}
.admmask{position:fixed;inset:0;z-index:90;display:none;align-items:center;justify-content:center;
 padding:20px;background:rgba(28,38,60,.36);
 backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px)}
.admmask.show{display:flex}
.admbox{position:relative;width:100%;max-width:356px;padding:26px 22px 20px;border-radius:22px}
.admback{position:absolute;top:12px;left:12px;display:inline-flex;align-items:center;gap:3px;
 padding:5px 10px 5px 7px;border-radius:99px;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.55);color:#5a6a81;font-family:inherit;font-size:12px;
 font-weight:700;cursor:pointer;transition:.2s}
.admback:hover{color:#31405e;background:rgba(255,255,255,.85)}
.admback .svgico{width:14px;height:14px}
.admtip{margin:28px 0 16px;padding:10px 12px;border-radius:12px;font-size:12.5px;line-height:1.75;
 color:#8a6d1a;background:rgba(255,190,80,.12);border:1px solid rgba(255,190,80,.42)}
.admrow{margin-bottom:12px}
.admrow span{display:block;font-size:12.5px;font-weight:700;color:#5a6a81;margin-bottom:6px}
.admrow input{width:100%;padding:11px 13px;border-radius:12px;font-family:inherit;font-size:14px;
 color:#243049;outline:none;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.66);transition:.2s}
.admrow input:focus{border-color:rgba(90,124,255,.6);box-shadow:0 0 0 3px rgba(90,124,255,.14)}
.admrow input[readonly]{background:rgba(232,238,250,.85);color:#71809b;cursor:not-allowed}
.admgo{width:100%;margin-top:4px;padding:12px;border-radius:14px;border:none;cursor:pointer;
 font-family:inherit;font-size:14.5px;font-weight:800;color:#fff;
 background:linear-gradient(135deg,#4f7cff,#8a5cff);
 box-shadow:0 8px 20px rgba(80,110,255,.26);transition:.2s}
.admgo:hover{filter:brightness(1.05)}
.admgo:active{transform:translateY(1px)}
.admgo:disabled{opacity:.65;cursor:not-allowed}
.admerr{min-height:18px;margin:8px 0 0;font-size:12.5px;color:#c0392b;text-align:center}
/* 右上角「你是谁？」与选姓名弹窗 */
.whoami{position:fixed;top:14px;right:14px;z-index:60;display:inline-flex;align-items:center;gap:6px;
 padding:7px 13px;border-radius:99px;font-family:inherit;font-size:12.5px;font-weight:700;
 color:#5a6a81;cursor:pointer;background:rgba(255,255,255,.62);
 border:1px solid rgba(255,255,255,.85);
 box-shadow:0 3px 10px rgba(31,45,80,.10), inset 0 1px 0 rgba(255,255,255,.75);
 backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);transition:.2s}
.whoami:hover{color:#31405e;background:rgba(255,255,255,.88);transform:translateY(-1px)}
.whoami.set{color:#2e7d5b;border-color:rgba(46,125,91,.35);background:rgba(236,250,244,.78)}
.namemask{position:fixed;inset:0;z-index:80;display:none;align-items:center;justify-content:center;
 padding:18px;background:rgba(28,38,60,.36);
 backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px)}
.namemask.show{display:flex}
.namebox{position:relative;width:100%;max-width:520px;max-height:88vh;overflow-y:auto;
 padding:26px 22px 22px;border-radius:22px}
.namebox::-webkit-scrollbar{width:8px}
.namebox::-webkit-scrollbar-thumb{background:rgba(120,140,180,.35);border-radius:99px}
.nmadmin{position:absolute;top:12px;left:12px;display:inline-flex;align-items:center;gap:4px;
 padding:5px 11px 5px 8px;border-radius:99px;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.55);color:#5a6a81;font-family:inherit;font-size:12px;
 font-weight:700;cursor:pointer;transition:.2s}
.nmadmin:hover{color:#31405e;background:rgba(255,255,255,.85)}
.nmback{position:absolute;top:12px;right:12px;display:inline-flex;align-items:center;gap:2px;
 padding:5px 10px 5px 6px;border-radius:99px;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.55);color:#5a6a81;font-family:inherit;font-size:12px;
 font-weight:700;cursor:pointer;transition:.2s}
.nmback:hover{color:#31405e;background:rgba(255,255,255,.85)}
.nmadmin .svgico,.nmback .svgico{width:14px;height:14px}
.nmtitle{text-align:center;font-size:23px;font-weight:800;color:#243049;
 background:linear-gradient(120deg,#2b3a67,#5b4b9e 55%,#1f6f8b);
 -webkit-background-clip:text;background-clip:text;color:transparent;margin:16px 0 6px}
.nmsub{text-align:center;font-size:12.5px;color:#8a97ab;margin-bottom:16px;line-height:1.6}
.nmcur{display:flex;align-items:center;justify-content:center;gap:8px;margin:0 auto 14px;
 width:fit-content;padding:6px 14px;border-radius:99px;background:rgba(79,124,255,.10);
 color:#3a5bcc;font-size:13px;font-weight:700}
.nmsec{font-size:12px;font-weight:700;color:#8a97ab;letter-spacing:.5px;margin:16px 0 9px}
.surlist{display:flex;flex-wrap:wrap;gap:8px}
.surbtn{min-width:50px;padding:9px 13px;border-radius:12px;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.6);font-family:inherit;font-size:15px;font-weight:700;
 color:#31405e;cursor:pointer;transition:.15s;text-align:center}
.surbtn:hover{background:rgba(255,255,255,.94);transform:translateY(-1px)}
.surbtn.on{background:linear-gradient(135deg,#4f7cff,#8a5cff);color:#fff;border-color:transparent;
 box-shadow:0 6px 16px rgba(80,110,255,.26)}
.namelist{display:flex;flex-wrap:wrap;gap:8px}
.nmbtn{padding:10px 16px;border-radius:12px;border:1px solid rgba(255,255,255,.85);
 background:rgba(255,255,255,.6);font-family:inherit;font-size:15px;font-weight:700;
 color:#31405e;cursor:pointer;transition:.15s}
.nmbtn:hover{background:rgba(255,255,255,.94);transform:translateY(-1px)}
.nmbtn.cur{background:linear-gradient(135deg,#2e9d6b,#3fbd82);color:#fff;border-color:transparent;
 box-shadow:0 6px 16px rgba(46,125,91,.26)}
@media(max-width:600px){
 .admbtn{top:10px;left:10px;padding:6px 11px}
 .whoami{top:10px;right:10px;padding:6px 11px}
 .surbtn{min-width:46px;padding:8px 11px;font-size:14.5px}
 .nmbtn{padding:9px 14px;font-size:14.5px}
}
/* 班级介绍弹窗 */
.clsmask{position:fixed;inset:0;z-index:92;display:none;align-items:center;justify-content:center;
 padding:20px;background:rgba(28,38,60,.38);
 -webkit-backdrop-filter:blur(5px);backdrop-filter:blur(5px)}
.clsmask.show{display:flex}
.clsbox{position:relative;width:100%;max-width:520px;max-height:86vh;overflow-y:auto;
 border-radius:22px;padding:26px 24px 22px;
 background:rgba(255,255,255,.88);}   /* 比通用 .glass 更实, 保证长文可读 */
.clsbox h3{font-size:20px;font-weight:800;color:#2b3a67;margin:0 0 4px}
.clsbox .clssub{font-size:12.5px;color:#8a97ab;letter-spacing:.4px;margin:0 0 18px}
.clsbox h4{font-size:14px;font-weight:700;color:#4a5b78;margin:18px 0 7px;
 display:flex;align-items:center;gap:7px}
.clsbox h4::before{content:'';width:3px;height:13px;border-radius:2px;
 background:linear-gradient(180deg,#5a7cff,#8a5cff)}
.clsbox p{font-size:14.5px;line-height:1.85;color:#3c4a63;margin:0 0 10px}
.clsbox .clskw{font-size:13.5px;color:#5a6a81;line-height:1.9;
 background:rgba(255,255,255,.5);border:1px solid rgba(255,255,255,.8);
 border-radius:12px;padding:11px 13px;margin-top:4px}
.clsclose{position:absolute;top:14px;right:14px;width:32px;height:32px;flex:0 0 auto;
 display:flex;align-items:center;justify-content:center;border:none;cursor:pointer;
 border-radius:10px;color:#63748e;background:rgba(120,140,180,.14);font-size:17px;
 font-family:inherit;transition:.18s}
.clsclose:hover{background:rgba(120,140,180,.28);color:#31405e}
.sitecls{cursor:pointer;font-family:inherit;transition:.18s}
.sitecls:hover{background:rgba(255,255,255,.85);color:#2b3a67}
@media(max-width:600px){
 .clsbox{padding:22px 18px 18px;max-height:84vh}
 .clsbox h3{font-size:18px}
 .clsbox p{font-size:14px;line-height:1.8}
}
__EMBED_CSS__
</style>
<div class="orb a"></div><div class="orb b"></div><div class="orb c"></div>
<header class=sitehead>
<a class=sitelink href="/" title="作业收集箱"><span class=sitetitle>作业收集箱</span></a>
</header>
<div class=siterule></div>
<div class=siteacts>
<button type=button class=admbtn id=admbtn title="管理员登录">
 <svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="10.5" width="14" height="9" rx="2"/><path d="M8.5 10.5V7.8a3.5 3.5 0 0 1 7 0v2.7"/></svg>管理员</button>
<button type=button class=whoami id=whoami title="选择你是谁">你是谁？</button>
</div>
<div class=admmask id=admmask>
 <div class="glass admbox">
  <button type=button class=admback id=admback>
   <svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m14.5 6-6 6 6 6"/></svg>返回</button>
  <p class=admtip>本窗口为管理员登录界面，交作业无需登录，误入请退出</p>
  <div class=admrow><span>账号</span><input id=admuser value="admin" readonly tabindex="-1"></div>
  <div class=admrow><span>密码</span><input id=admpwd type=password autocomplete=off spellcheck=false placeholder="请输入管理员密码"></div>
  <button type=button class=admgo id=admgo>登录</button>
  <p class=admerr id=admerr></p>
 </div>
</div>
<div class=namemask id=namemask>
 <div class="glass namebox">
  <button type=button class=nmadmin id=nmadmin>
   <svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="10.5" width="14" height="9" rx="2"/><path d="M8.5 10.5V7.8a3.5 3.5 0 0 1 7 0v2.7"/></svg>管理员</button>
  <button type=button class=nmback id=nmback>
   <svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m14.5 6-6 6 6 6"/></svg>返回</button>
  <div class=nmtitle>你是谁？</div>
  <div class=nmsub id=nmsub>先选你的姓氏，再点你的名字</div>
  <div class=nmcur id=nmcur style="display:none"></div>
  <div id=surview>
   <div class=nmsec>第一步 · 选择姓氏</div>
   <div class=surlist id=surlist></div>
  </div>
  <div id=nameview style="display:none">
   <div class=nmsec id=namehdr>第二步 · 选择姓名</div>
   <div class=namelist id=namelist></div>
  </div>
 </div>
</div>
<div class=wrap>
<h1>作业提交</h1>
<p class=sub>一次上传 1 个文件 · 文档 / 表格 / 压缩包 / 图片</p>
__ANNOUNCE__
<div class="glass tool">
 <span class=tsel><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹</label><select id=folder>__FOLDERS__</select></span>
 <span class="tsel tsel-ym"><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M8 3.5v4M16 3.5v4M4 10h16"/></svg>年月</label><select id=fy title="按年份筛选文件夹">__YEARS__</select><select id=fm title="按月份筛选文件夹">__MONTHS__</select></span>
 <span class=dlhint id=dlhint></span>
</div>
<p class=ymhint id=ymhint></p>
<div class="glass drop" id=drop>
 <div class=ico><svg width="38" height="38" viewBox="0 0 24 24" fill="none" stroke="url(#ig)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><defs><linearGradient id="ig" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4f7cff"/><stop offset="1" stop-color="#8a5cff"/></linearGradient></defs><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg></div>
 <b>__PICK_TITLE__</b>
 <small>__LIMIT_HINT__</small>
</div>
<input type=file id=pick accept="*/*"__MULTIPLE__>
<div class="glass flist" id=flist></div>
<div class="glass total" id=total>
 <div class=trow><span class=lbl>总体进度</span><span class=cnt id=tcnt></span></div>
 <div class=tbar><i id=tbar></i></div>
</div>
<div class=acts>
 <button class=cta id=go style="display:none">开始上传</button>
 <button class="btn danger" id=call>✕ 取消全部</button>
 <button class=btn id=clear>清空列表</button>
</div>
<p class=msg id=msg></p>
__BEIAN__
</div>
<div class=mask id=dupmask>
 <div class="glass dlg">
  <h3><svg class=svgico style="color:#b8860b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.5 2.8 20h18.4Z"/><path d="M12 10v4"/><path d="M12 17.2v.1"/></svg>检测到重复提交</h3>
  <p class=dtext id=duptext></p>
  <div class=duplist id=duplist></div>
  <div class=dlgbtns>
   <button class=cta id=dupReplace>替换</button>
   <button class="btn danger" id=dupCancel>取消上传</button>
  </div>
 </div>
</div>
<div class=mask id=whomask>
 <div class="glass dlg">
  <h3><svg class=svgico style="color:#b8860b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8.2" r="3.6"/><path d="M4.8 20c.7-3.6 3.6-5.6 7.2-5.6s6.5 2 7.2 5.6"/></svg>你是谁？</h3>
  <p class=dtext id=whotext></p>
  <div class=dlgbtns id=whobtns>
   <button class=cta id=whofile></button>
   <button class="btn" id=whopick></button>
   <button class="btn danger" id=whonone>都不是</button>
  </div>
 </div>
</div>
<div class=mask id=smallmask>
 <div class="glass dlg">
  <h3><svg class=svgico style="color:#b8860b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.5 2.8 20h18.4Z"/><path d="M12 10v4"/><path d="M12 17.2v.1"/></svg>文件可能有问题</h3>
  <p class=dtext>以下文件小于 1KB，可能没传对或者打不开：</p>
  <div class=duplist id=smalllist></div>
  <p class=dtext>确定仍要上传吗？</p>
  <div class=dlgbtns>
   <button class=cta id=smallOk>确定上传</button>
   <button class="btn danger" id=smallCancel>取消</button>
  </div>
 </div>
</div>
<script>
const drop=document.getElementById('drop'),pick=document.getElementById('pick'),
 go=document.getElementById('go'),flist=document.getElementById('flist'),
 fself=document.getElementById('folder'),totalBox=document.getElementById('total'),
 tbar=document.getElementById('tbar'),tcnt=document.getElementById('tcnt'),
 callBtn=document.getElementById('call'),clearBtn=document.getElementById('clear'),
 msg=document.getElementById('msg'),
 dupmask=document.getElementById('dupmask'),duptext=document.getElementById('duptext'),
 duplist=document.getElementById('duplist'),dupReplace=document.getElementById('dupReplace'),
 dupCancel=document.getElementById('dupCancel'),
 smallmask=document.getElementById('smallmask'),smalllist=document.getElementById('smalllist'),
 smallOk=document.getElementById('smallOk'),smallCancel=document.getElementById('smallCancel'),
 whomask=document.getElementById('whomask'),whotext=document.getElementById('whotext'),
 whofile=document.getElementById('whofile'),whopick=document.getElementById('whopick'),
 whonone=document.getElementById('whonone');
let dupQ=[], dupBusy=false;
const MAX_MB=__MAX_MB__, MAX_FILES=__MAX_FILES__, ADMIN_MODE=__ADMIN_MODE__,
      MAX_CONC=ADMIN_MODE?5:1;  /* 管理端并发 5(浏览器同域 HTTP/1.1 约 6 条连接, 设 Infinity 不会更快只会瞬时压服务端), 学生端串行 */;
function extRejectMsg(allowed, cur){
 var curTxt=cur?('.'+cur):'（没有扩展名）';
 return '当前文件夹仅支持以下扩展名『'+allowed.join('/')+'』，你上传的文件扩展名为『'+curTxt+'』，不合法。\\n'
  +'修改扩展名请勿直接将文件重命名修改，应该使用特定的工具进行修改文件格式。直接使用重命名修改扩展名是无效的。';
}
const UPLOAD_TOKEN='__UPLOAD_TOKEN__';
const MAX_SIZE=MAX_MB*1024*1024;
const BLOCKED=['exe','bat','cmd','com','scr','msi','apk','jar','vbs','ps1','sh','dll','so'];
let queue=[],seq=0,running=0,canceled=false,started=false;
function fmt(b){return b>=1048576?(b/1048576).toFixed(1)+' MB':(b/1024).toFixed(0)+' KB'}
function esc(s){return s.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function extOf(n){const i=n.lastIndexOf('.');return i<0?'':n.slice(i+1).toLowerCase()}
function stemOf(n){const i=n.lastIndexOf('.');return (i<0?n:n.slice(0,i)).trim().toLowerCase()}
function totalBytes(){return queue.reduce((s,t)=>s+t.file.size,0)}
function sentBytes(){return queue.reduce((s,t)=>s+(t.finished&&t.status!=='error'?t.file.size:(t.status==='uploading'?t.file.size*t.pct/100:0)),0)}
function folderClosed(){var o=fself.options[fself.selectedIndex];if(!o)return false;var ts=parseInt(o.dataset.deadlineTs||'0',10);return o.dataset.closed==='1'||(ts>0&&Date.now()>ts)}
function folderDeadlineText(){var o=fself.options[fself.selectedIndex];return o?(o.dataset.deadline||''):''}
drop.onclick=()=>pick.click();
pick.onchange=()=>{addFiles(pick.files);pick.value='';};
// 移动端 accept 策略分两种环境(实测差异很大, 不能一刀切):
// 1) 微信内置浏览器(安卓 X5 / iOS WKWebView): 不解析扩展名白名单, 只认 image/* video/* */* 这类粗粒度 MIME。
//    给它扩展名列表会被当成"未知类型", 菜单退化成只剩拍照/相册。所以微信里必须用 */*,
//    它会给出自己的完整菜单: 拍照 / 从相册选择 / 从微信聊天记录选择文件。
// 2) 其他手机浏览器: 必须用明确的文档扩展名列表; 一旦混进 .jpg/.png/.mp4 这类媒体类型,
//    安卓会把 accept 归并成 image/*+video/*, 「文件」入口就消失了。
(function(){
 var ua=navigator.userAgent||'';
 if(!/Android|iPhone|iPad|iPod|Mobile/i.test(ua))return;
 if(/MicroMessenger/i.test(ua)){ pick.setAttribute('accept','*/*'); return; }
 pick.setAttribute('accept',
  '.doc,.docx,.xls,.xlsx,.ppt,.pptx,.pdf,.txt,.md,.csv,.zip,.rar,.7z,.tar,.gz,.wps,.et,.dps,.odt,.ods,.odp,.c,.cpp,.h,.py,.java,.js,.json,.html,.css,.sql,.ipynb,.tex,.go,.rs,.php,.xml,.yaml,.yml');
})();
// 文件夹按「年月」筛选: 默认只列当前年、当前月创建的文件夹。
// 若当月一个文件夹都没有(月初还没建任务), 自动退回"全部", 否则学生选不到文件夹、交不了作业。
(function(){
 var fy=document.getElementById('fy'),fm=document.getElementById('fm'),
     fs=document.getElementById('folder'),hint=document.getElementById('ymhint'),
     dlhint=document.getElementById('dlhint');
 if(!fy||!fm||!fs)return;
 var src=Array.prototype.slice.call(fs.querySelectorAll('option[data-ym]'))
   .map(function(o){return {v:o.value,t:o.textContent,ym:o.dataset.ym||'',dlYm:o.dataset.dlYm||'',dl:o.dataset.deadline||'',ts:o.dataset.deadlineTs||'',cl:o.dataset.closed||'',ext:o.dataset.ext||''}});
 if(!src.length){if(hint){hint.textContent='还没有任何文件夹，请联系老师新建';hint.classList.add('show')}return}
 var now=new Date(),
     curY=String(now.getFullYear()),
     curM=('0'+(now.getMonth()+1)).slice(-2),
     fellBack=false;
 function isClosedOpt(o){
  if(!o)return false;
  var ts=parseInt(o.dataset.deadlineTs||'0',10);
  return o.dataset.closed==='1'||(ts>0&&Date.now()>ts);
 }
 function syncDL(){
  if(!dlhint)return;
  var o=fs.options[fs.selectedIndex], d=o?(o.dataset.deadline||''):'', closed=isClosedOpt(o);
  if(d){dlhint.textContent=(closed?(ADMIN_MODE?'已截止（管理员不受限）':'已截止 '):'截止 ')+d;dlhint.classList.toggle('closed',closed);dlhint.classList.add('show')}
  else {dlhint.textContent='';dlhint.classList.remove('show');dlhint.classList.remove('closed')}
 }
 function render(){
  var y=fy.value,m=fm.value,prev=fs.value;
  // 命中"创建年月"或"截止年月"都算: 跨月作业(11.28创建/12.3截止)在两个月都能看到
  var _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(m==='all'||v.slice(5,7)===m)};
  var list=src.filter(function(o){
   if(!o.ym)return y==='all'&&m==='all';
   return _hit(o.ym)||_hit(o.dlYm);
  });
  while(fs.firstChild)fs.removeChild(fs.firstChild);
  var ph=document.createElement('option');
  ph.value='';ph.disabled=true;ph.selected=true;ph.textContent='请选择文件夹';
  fs.appendChild(ph);
  list.forEach(function(o){
   var e=document.createElement('option');e.value=o.v;e.textContent=o.t;
   e.dataset.deadline=o.dl||'';e.dataset.deadlineTs=o.ts||'';
   if(o.cl)e.dataset.closed='1';
   if(o.ext)e.dataset.ext=o.ext;
   fs.appendChild(e);
  });
  fs.value=list.some(function(o){return o.v===prev})?prev:'';
  syncDL();
  if(hint){
   if(!list.length){hint.textContent='所选年月没有文件夹，请换个年月，或选「全部」';hint.classList.add('show')}
   else if(fellBack){hint.textContent='当前年月暂无新建文件夹，已显示最近有文件夹的月份';hint.classList.add('show')}
   else {hint.textContent='';hint.classList.remove('show')}
  }
  return list.length;
 }
 var _yms=src.map(function(o){return o.ym}).filter(Boolean).sort().reverse();
 fy.value=[].some.call(fy.options,function(o){return o.value===curY})?curY:'all';
 fm.value=curM;
 if(!render()&&_yms.length){fellBack=true;fy.value=_yms[0].slice(0,4);fm.value=_yms[0].slice(5,7);render()}
 fy.onchange=fm.onchange=function(){fellBack=false;render()};
 fs.addEventListener('change',syncDL);
})();
drop.ondragover=e=>{e.preventDefault();drop.classList.add('on')};
drop.ondragleave=()=>drop.classList.remove('on');
drop.ondrop=e=>{e.preventDefault();drop.classList.remove('on');addFiles(e.dataTransfer.files)};
function addFiles(list){
 // 截止限制只对同学生效: 管理员上传不受截止时间约束(后端 /upload、/api/upload 同样跳过)
 if(!ADMIN_MODE&&folderClosed()){var _dm='该文件夹已于 '+folderDeadlineText()+' 截止，不能再上传';msg.textContent=_dm;msg.className='msg err';alert(_dm);return;}
 if(started&&queue.some(t=>t.status==='pending'||t.status==='uploading')){
  msg.textContent='还有文件在上传中，请等待完成或取消后再添加';msg.className='msg err';return;}
 if(MAX_FILES<=1){
  // 同学端只允许 1 个文件: 再选新文件就替换掉列表里原来的那个
  const _arr=Array.prototype.slice.call(list);
  if(!_arr.length)return;
  list=_arr.slice(0,1);
  queue.length=0;
 }
 let reject=0;
 const _fo=fself.options[fself.selectedIndex];
 const allowed=(_fo&&_fo.dataset.ext)?_fo.dataset.ext.split(',').map(x=>x.trim().toLowerCase()).filter(Boolean):[];
 for(const f of list){
  if(queue.length>=MAX_FILES){msg.textContent='一次最多提交 '+MAX_FILES+' 个文件';msg.className='msg err';break;}
  const e=extOf(f.name);
  if(!ADMIN_MODE&&allowed.length&&!allowed.includes('.'+e)){var _em=extRejectMsg(allowed,e);queue.push(mk(f,'error',_em.split('\\n')[0]));alert(_em);reject++;continue;}
  if(!ADMIN_MODE&&BLOCKED.includes(e)){queue.push(mk(f,'error','不支持的文件类型：.'+e));reject++;continue;}
  if(!ADMIN_MODE&&f.size>MAX_SIZE){queue.push(mk(f,'error','单个文件超过 '+MAX_MB+'MB 限制'));reject++;continue;}
  if(queue.some(t=>t.status!=='error'&&stemOf(t.file.name)===stemOf(f.name))){
   queue.push(mk(f,'error','与列表中已有文件同名（后缀不同也算，只能保留一个）'));continue;}
  queue.push(mk(f,'pending','',!ADMIN_MODE&&f.size<=1024));
 }
 msg.textContent='';msg.className='msg';
 render();
}
function mk(file,status,msg2,small){return {id:++seq,file,status:status,msg:msg2,pct:0,retry:0,xhr:null,finished:false,small:!!small}}
function stTxt(t){
 if(t.status==='pending')return t.retry?('等待重试 '+t.retry+'/2'):'等待中';
 if(t.status==='uploading')return t.pct+'%';
 if(t.status==='done')return '已上传';
 if(t.status==='skipped')return '⏭ 已跳过';
 if(t.status==='canceled')return '已取消';
 if(t.status==='error')return '失败';
 return '';}
function render(){
 flist.style.display=queue.length?'block':'none';
 fself.disabled=!!started;  // 上传期间锁定文件夹选择
 go.style.display=(queue.some(t=>t.status==='pending'&&!started)&&!started)?'block':'none';
 callBtn.className='btn danger'+(started&&queue.some(t=>t.status==='uploading'||t.status==='pending')?' show':'');
 clearBtn.className='btn'+(queue.length&&!started?' show':'');
 let html='';
 for(const t of queue){
  html+='<div class="fitem '+t.status+'"><div class=frow>'
   +'<span class=fnm2 title="'+esc(t.file.name)+'"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3.5H7.5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8Z"/><path d="M14 3.5V8h4.5"/></svg> '+esc(t.file.name)+'</span>'
   +'<span class=fsz2>'+fmt(t.file.size)+'</span>'
   +'<span class="fst '+t.status+'">'+stTxt(t)+'</span>'
   +((t.status==='pending'&&!started)||(t.status==='uploading')
     ?'<button class=canc data-id='+t.id+'>✕</button>':'')
   +'</div>'
   +(t.status==='uploading'?'<div class=fbar><i style="width:'+t.pct+'%"></i></div>':'')
   +(t.msg?'<div class=ferr>'+esc(t.msg)+'</div>':'')
   +(t.small&&t.status==='pending'?'<div class=ferr style="color:#b8860b">文件小于 1KB，请检查是否传对、能否正常打开</div>':'')
   +'</div>';
 }
 flist.innerHTML=html;
 flist.querySelectorAll('.canc').forEach(b=>b.onclick=()=>cancelOne(+b.dataset.id));
 updateTotal();
}
function updateTotal(){
 const up=queue.some(t=>t.status==='uploading')||(started&&queue.some(t=>t.status==='pending'));
 totalBox.style.display=up?'block':'none';
 if(!up)return;
 const tot=totalBytes(),sent=sentBytes();
 tbar.style.width=(tot?Math.round(sent/tot*100):0)+'%';
 const ok=queue.filter(t=>t.status==='done'||t.status==='skipped').length;
 const bad=queue.filter(t=>t.status==='error').length;
 tcnt.textContent='已完成 '+ok+'/'+queue.length+' 个'+(bad?(' · 失败 '+bad+' 个'):'');
}
let uploadFolder='';  // 开始上传时锁定, 防止上传途中切换文件夹
let replaceSet=new Set();  // 弹窗里选了「替换原文件」的文件 id
// 当前同学在「你是谁？」里确认过的身份(存在浏览器本地)
function getWho(){try{return localStorage.getItem('hw_who_name')||''}catch(e){return ''}}
// 上传前核对身份: 文件名显示的提交人 与 本人选的身份 不一致时, 让同学自己确认
function askWho(t,fileWho,picked){
 whotext.innerHTML='文件名显示：<b>'+esc(fileWho)+'</b><br>'+
  '你选择的名字：<b>'+esc(picked)+'</b>'+
  '<br><span style="font-size:12.5px;color:#8a97ab">两者不一致，请点你的真实姓名</span>'+
  '<br><span style="font-size:12px;color:#a5b0c2">文件：'+esc(t.file.name)+'</span>';
 whofile.textContent=fileWho;
 whopick.textContent=picked;
 whomask.classList.add('on');
 return new Promise(res=>{
  function done(v){whomask.classList.remove('on');res(v)}
  function remember(n){if(window.__setWhoName)window.__setWhoName(n)}
  whofile.onclick=()=>{t.who=fileWho;remember(fileWho);done(true)};
  whopick.onclick=()=>{t.who=picked;done(true)};
  whonone.onclick=()=>{
   whomask.classList.remove('on');
   if(!window.__openWhoPicker){res(false);return}
   window.__openWhoPicker().then(function(n){
    if(n){t.who=n;res(true)}else{res(false)}
   });
  };
 });
}
function precheckWho(){
 const pend=queue.filter(t=>t.status==='pending');
 const chosen=getWho();
 if(!chosen||!pend.length)return Promise.resolve(true);
 return Promise.all(pend.map(t=>{
  const fd=new FormData();
  fd.append('folder',uploadFolder);
  fd.append('name',t.file.name);
  return fetch('/upload/check',{method:'POST',body:fd})
   .then(r=>r.json()).catch(()=>({}));
 })).then(rs=>{
  // 只在「两边都能确认、且不一致」时才问; 文件名认不出(空)的直接用所选名字命名
  const bad=pend.map((t,i)=>({t,who:((rs[i]||{}).student)||''}))
    .filter(x=>x.who&&x.who!==chosen);
  if(!bad.length)return true;
  // 串行逐个确认; 前一个文件里改了身份后, 后面的文件按新身份重新判断
  return bad.reduce((p,x)=>p.then(ok=>{
   if(!ok)return false;
   const now=getWho();
   if(!now||x.who===now)return true;
   return askWho(x.t,x.who,now);
  }), Promise.resolve(true));
 });
}
// 上传前查重: 该文件夹内是否已有「这个同学」的文件, 有就让用户选 替换/取消上传
function precheck(){
 const pend=queue.filter(t=>t.status==='pending');
 if(!pend.length)return Promise.resolve(true);
 return Promise.all(pend.map(t=>{
  const fd=new FormData();
  fd.append('folder',uploadFolder);
  fd.append('name',t.file.name);
  const who=t.who||getWho(); if(who)fd.append('chosen',who);
  return fetch('/upload/check',{method:'POST',body:fd})
   .then(r=>r.json()).catch(()=>({dup:false}));
 })).then(rs=>{
  const dups=pend.filter((t,i)=>rs[i]&&rs[i].dup);
  if(!dups.length)return true;
  const first=dups[0], fr=rs[pend.indexOf(first)];
  const oldName=(fr.existing&&fr.existing[0])||'原文件';
  duptext.textContent='你已经在该文件夹上传了「'+oldName+'」，请问该新文件要如何处理？';
  duplist.innerHTML=dups.slice(1).map(t=>{
   const r=rs[pend.indexOf(t)], o=(r.existing&&r.existing[0])||'原文件';
   return '<div class=dupitem>你已经在该文件夹上传了「'+esc(o)+'」，请问该新文件要如何处理？</div>';
  }).join('');
  dupmask.classList.add('on');
  return new Promise(res=>{
   dupReplace.onclick=()=>{dupmask.classList.remove('on');
    dups.forEach(t=>replaceSet.add(t.id));res(true);};
   dupCancel.onclick=()=>{dupmask.classList.remove('on');res(false);};
  });
 });
}
// 小文件确认: ≤1KB 的文件先弹窗问过再传
function askSmall(){
 const smalls=queue.filter(t=>t.status==='pending'&&t.small);
 if(!smalls.length)return Promise.resolve(true);
 smalllist.innerHTML=smalls.map(t=>'<div class=dupitem><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3.5H7.5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8Z"/><path d="M14 3.5V8h4.5"/></svg> '+esc(t.file.name)+'（'+fmt(t.file.size)+'）</div>').join('');
 smallmask.classList.add('on');
 return new Promise(res=>{
  smallOk.onclick=()=>{smallmask.classList.remove('on');res(true);};
  smallCancel.onclick=()=>{smallmask.classList.remove('on');res(false);};
 });
}
go.onclick=()=>{
 if(!fself.value){msg.textContent='请先选择要提交到的文件夹';msg.className='msg err';return;}
 // 截止限制只对同学生效: 管理员上传不受截止时间约束(后端 /upload、/api/upload 同样跳过)
 if(!ADMIN_MODE&&folderClosed()){var _dm='该文件夹已于 '+folderDeadlineText()+' 截止，不能再上传';msg.textContent=_dm;msg.className='msg err';alert(_dm);return;}
 if(!ADMIN_MODE){
  const _fo=fself.options[fself.selectedIndex];
  const allowed=(_fo&&_fo.dataset.ext)?_fo.dataset.ext.split(',').map(x=>x.trim().toLowerCase()).filter(Boolean):[];
  if(allowed.length){
   const bad=queue.filter(t=>{const e=extOf(t.file.name);return e&&!allowed.includes('.'+e)});
   if(bad.length){var _bm=extRejectMsg(allowed,extOf(bad[0].file.name));msg.textContent=_bm.split('\\n')[0];msg.className='msg err';alert(_bm);return;}
  }
 }
 uploadFolder=fself.value;
 go.disabled=true;
 if(ADMIN_MODE){go.disabled=false;started=true;canceled=false;render();tick();return;}
 askSmall().then(ok=>{
  if(!ok){go.disabled=false;return;}
  return precheckWho().then(okW=>{
   if(!okW){go.disabled=false;return;}
   return precheck().then(ok2=>{
    go.disabled=false;
    if(!ok2||canceled)return;
    started=true;canceled=false;render();tick();
   });
  });
 });};
function conc(){return MAX_CONC}  /* 并发数: 内部固定 3, 不再暴露成用户可配的第二个"数量"概念 */
function tick(){
 if(canceled)return;
 while(running<conc()){
  const t=queue.find(x=>x.status==='pending');
  if(!t)break;
  send(t);
 }
 const busy=queue.some(x=>x.status==='pending'||x.status==='uploading');
 if(!busy){ finish(); }
 render();
}
function showDupRetry(t, oldName){
 // 多个文件同时 409 时排队逐个询问: 只用一个弹窗, 每次只绑定当前这个文件,
 // 处理完再弹下一个。原来直接赋值 onclick 会被后一个覆盖, 前面的文件永远无法替换/取消。
 dupQ.push({t:t,old:oldName});
 if(!dupBusy)nextDup();
}
function nextDup(){
 if(!dupQ.length){dupBusy=false;return;}
 var it=dupQ.shift(), tt=it.t;
 dupBusy=true;
 duptext.textContent='你已经在该文件夹上传了「'+(it.old||'原文件')+'」，请问该新文件要如何处理？';
 duplist.innerHTML='';
 dupmask.classList.add('on');
 dupReplace.onclick=function(){
  dupmask.classList.remove('on');
  replaceSet.add(tt.id);
  tt.finished=false;tt.status='pending';tt.pct=0;tt.msg='';
  render();send(tt);
  dupBusy=false;nextDup();  // 同步推进: 与 showDupRetry 共用唯一路径, 避免竞态覆盖 handler
 };
 dupCancel.onclick=function(){
  dupmask.classList.remove('on');
  tt.finished=true;tt.status='canceled';tt.msg='已取消上传';
  render();tick();
  dupBusy=false;nextDup();  // 同步推进: 与 showDupRetry 共用唯一路径, 避免竞态覆盖 handler
 };
}
function send(t){
 // 关键: 重试/重发时必须复位 finished 与进度, 否则上一次失败留下的 finished=true
 // 会让这次请求的 onload 直接 return, 结果被丢弃, 界面永远停在"上传中/0%"
 t.finished=false;t.pct=0;
 t.status='uploading';t.msg='';running++;
 const fd=new FormData();
 fd.append('file',t.file);
 fd.append('folder',uploadFolder);
 if(ADMIN_MODE&&UPLOAD_TOKEN)fd.append('token',UPLOAD_TOKEN);
 if(replaceSet.has(t.id))fd.append('replace','1');
 // 已确认的身份: 文件名认不出人时, 服务端用它按模板命名
 const _who=t.who||getWho();
 if(!ADMIN_MODE&&_who)fd.append('chosen',_who);
 const xhr=new XMLHttpRequest();t.xhr=xhr;
 // 看门狗: 30 秒没有任何字节进展 → 判定连接已"黑洞"(换网/休眠/隧道重连),
 // 主动 abort 交给 onabort 走自动重试, 避免永久卡在 0% 没有任何提示
 let lastOk=Date.now(),seen=-1;
 const wd=setInterval(()=>{
  if(t.finished){clearInterval(wd);return;}
  if(t.pct!==seen){seen=t.pct;lastOk=Date.now();return;}
  if(Date.now()-lastOk>=30000){
   clearInterval(wd);t.stalled=true;
   t.msg='连接无响应 '+(t.pct||0)+'%（网络切换或服务重启），正在重试…';render();
   try{xhr.abort();}catch(e){}
  }
 },2000);
 xhr.open('POST','/upload');
 xhr.upload.onprogress=e=>{if(e.lengthComputable){t.pct=Math.round(e.loaded/e.total*100);render();}};
 xhr.onload=()=>{ if(t.finished)return; clearInterval(wd);t.finished=true; running--;
  if(xhr.status===200){
   try{const r=JSON.parse(xhr.responseText);
    t.status=(r.status==='skipped')?'skipped':'done';t.msg='';
   }catch(e){t.status='done';}
  }else if(xhr.status===413){t.status='error';t.msg='文件过大，服务器拒绝接收';}
  else if(xhr.status===400||xhr.status===403){
   t.status='error';
   let _full='';
   try{const _j=JSON.parse(xhr.responseText||'{}');_full=(_j&&_j.message)||''}catch(e){}
   if(!_full){
    _full=(xhr.responseText||'').replace(/<[^>]*>/g,' ').replace(/\\s+/g,' ').trim()
     .replace(/^\\s*(40[03]|403)\\s*(Bad Request|Forbidden)?\\s*/i,'');
   }
   t.msg=_full?(_full.split('\\n')[0]||'').slice(0,140):'服务器拒绝该文件';
   if(/文件内容与扩展名不符|文件格式不符合|真实文件格式|截止|不合法/.test(_full))alert(_full);
  }
  else if(xhr.status===409){
   t.status='error';t.msg='检测到重复提交';
   var _dr={};try{_dr=JSON.parse(xhr.responseText||'{}')}catch(e){}
   showDupRetry(t,(_dr.existing&&_dr.existing[0])||'原文件');
   render();
   tick();   // 必须继续派发: 否则并发多个 409 后 pending 文件会永久停在"等待中"
   return;
  }
  else{t.status='error';t.msg='服务器错误 ('+xhr.status+')';}
  render();tick();};
 xhr.onerror=xhr.onabort=()=>{ if(t.finished)return; clearInterval(wd);t.finished=true; running--;
  if(t.canceledByUser){t.status='canceled';t.msg='已取消';}
  else if(t.retry<2){t.retry++;
   t.msg=(t.stalled?'连接无响应，':'网络中断，')+'自动重试 '+t.retry+'/2';
   t.status='pending';t.pct=0;
   setTimeout(()=>{if(!canceled){t.finished=false;send(t);}},t.retry*900);}
  else{t.status='error';
   t.msg=t.stalled?'连接无响应，已重试 2 次仍失败（请刷新页面后重传）'
                  :'网络错误，已自动重试 2 次仍失败';}
  render();tick();};
 xhr.send(fd);
}
function cancelOne(id){
 const t=queue.find(x=>x.id===id);
 if(!t||(t.status!=='pending'&&t.status!=='uploading'))return;
 t.canceledByUser=true;
 if(t.status==='uploading'&&t.xhr&&!t.finished){t.xhr.abort();}
 else{t.finished=true;t.status='canceled';t.msg='已取消';render();tick();}
}
callBtn.onclick=()=>{ canceled=true;
 for(const t of queue){
  if(t.status==='pending'&&!t.finished){t.finished=true;t.status='canceled';t.msg='已取消';}
  if(t.status==='uploading'&&t.xhr&&!t.finished){t.xhr.abort();}
 }
 render();};
clearBtn.onclick=()=>{ if(started&&queue.some(t=>t.status==='uploading'||t.status==='pending'))return;
 queue=[];started=false;canceled=false;replaceSet.clear();msg.textContent='';msg.className='msg';render();};
function finish(){
 if(!started)return;
 const ok=queue.filter(t=>t.status==='done').length;
 const sk=queue.filter(t=>t.status==='skipped').length;
 const bad=queue.filter(t=>t.status==='error').length;
 const cd=queue.filter(t=>t.status==='canceled').length;
 if(bad){msg.textContent='完成：'+ok+' 成功'+(sk?(', '+sk+' 跳过'):'')+'，'+bad+' 失败'+(cd?(', '+cd+' 取消'):'');msg.className='msg err';}
 else if(ok||sk){msg.textContent='🎉 全部完成：'+ok+' 成功'+(sk?(', '+sk+' 跳过'):'')+(cd?(', '+cd+' 取消'):'');msg.className='msg';}
 started=false;
}
render();
// 管理员登录弹窗: 账号固定 admin, 只校验密码; 通过后跳到管理页
(function(){
 var btn=document.getElementById('admbtn'),mask=document.getElementById('admmask'),
     back=document.getElementById('admback'),go=document.getElementById('admgo'),
     pwd=document.getElementById('admpwd'),err=document.getElementById('admerr');
 if(!btn||!mask||!go)return;
 function open(){mask.classList.add('show');err.textContent='';
  setTimeout(function(){try{pwd.focus()}catch(e){}},80)}
 function close(){mask.classList.remove('show');pwd.value='';err.textContent='';go.disabled=false;go.textContent='登录'}
 btn.onclick=open;
 back.onclick=close;
 mask.onclick=function(e){if(e.target===mask)close()};
 document.addEventListener('keydown',function(e){
  if(e.key==='Escape'&&mask.classList.contains('show'))close();});
 if(pwd)pwd.onkeydown=function(e){if(e.key==='Enter')go.click()};
 go.onclick=function(){
  var p=(pwd.value||'').trim();
  if(!p){err.textContent='请输入密码';pwd.focus();return}
  go.disabled=true;go.textContent='登录中…';err.textContent='';
  fetch('/admin/login',{method:'POST',
   headers:{'Content-Type':'application/x-www-form-urlencoded'},
   body:'password='+encodeURIComponent(p)})
   .then(function(r){return r.json()})
   .then(function(d){
    if(d&&d.ok){location.href=d.url}
    else{err.textContent=(d&&d.msg)||'密码错误';pwd.value='';pwd.focus();}
   })
   .catch(function(){err.textContent='网络异常，请重试'})
   .then(function(){go.disabled=false;go.textContent='登录'});
 };
})();
// 「你是谁？」选姓名弹窗：姓氏按百家姓排序(其余按拼音)，选完姓氏再列该姓的人
(function(){
 var NAMES=__NAMES_JSON__;
 if(!NAMES||!NAMES.length)return;
 var mask=document.getElementById('namemask'),btn=document.getElementById('whoami'),
     surlist=document.getElementById('surlist'),namelist=document.getElementById('namelist'),
     surview=document.getElementById('surview'),nameview=document.getElementById('nameview'),
     namehdr=document.getElementById('namehdr'),nmsub=document.getElementById('nmsub'),
     nmcur=document.getElementById('nmcur'),nmback=document.getElementById('nmback'),
     nmadmin=document.getElementById('nmadmin');
 if(!mask||!btn||!surlist)return;
 var KEY='hw_who_name';
 var BAI="赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄家封芮羿储靳邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘斜厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公";
 var order={};
 for(var i=0;i<BAI.length;i++){if(order[BAI.charAt(i)]===undefined)order[BAI.charAt(i)]=i;}
 var SUR=function(n){return (n||'').charAt(0)};
 var surs=[],seen={};
 NAMES.forEach(function(n){var s=SUR(n);if(s&&!seen[s]){seen[s]=1;surs.push(s)}});
 surs.sort(function(a,b){
  var ia=order[a],ib=order[b];
  if(ia===undefined)ia=1e9; if(ib===undefined)ib=1e9;
  if(ia!==ib)return ia-ib;
  return a.localeCompare(b,'zh-CN');
 });
 var picked='',pickResolve=null;
 function getCur(){try{return localStorage.getItem(KEY)||''}catch(e){return ''}}
 function setCur(v){try{localStorage.setItem(KEY,v)}catch(e){}}
 function markSur(s){
  [].forEach.call(surlist.children,function(el){
   el.className='surbtn'+(el.textContent===s?' on':'');
  });
 }
 function peopleOf(s){return NAMES.filter(function(n){return SUR(n)===s})}
 function renderSurs(){
  surlist.innerHTML='';
  surs.forEach(function(s){
   var b=document.createElement('button');
   b.type='button';b.className='surbtn'+(s===picked?' on':'');b.textContent=s;
   b.onclick=function(){
    picked=s;
    var list=peopleOf(s);
    // 该姓只有一个人: 不用再点姓名, 直接选中
    if(list.length===1){choose(list[0]);return}
    showNames(s);
   };
   surlist.appendChild(b);
  });
  surview.style.display='';nameview.style.display='none';
  nmsub.textContent='先选你的姓氏，再点你的名字';
 }
 function showNames(s){
  surview.style.display='none';nameview.style.display='';
  nmsub.textContent='点你的名字完成选择；选错了点右上角「返回」重选姓氏';
  var list=peopleOf(s);
  namehdr.textContent='第二步 · 选姓名（'+s+'姓 · '+list.length+' 人）';
  namelist.innerHTML='';
  var cur=getCur();
  list.forEach(function(n){
   var b=document.createElement('button');
   b.type='button';b.className='nmbtn'+(n===cur?' cur':'');b.textContent=n;
   b.onclick=function(){choose(n)};
   namelist.appendChild(b);
  });
  markSur(s);
 }
 function updateBadge(){
  var c=getCur();
  if(c){btn.textContent=c;btn.classList.add('set')}
  else{btn.textContent='你是谁？';btn.classList.remove('set')}
 }
 function open(){
  picked='';renderSurs();
  var c=getCur();
  if(c){nmcur.style.display='';nmcur.textContent='当前：'+c}
  else{nmcur.style.display='none'}
  mask.classList.add('show');
 }
 function choose(n){
  setCur(n);updateBadge();
  var r=pickResolve;pickResolve=null;
  mask.classList.remove('show');
  if(r)r(n);
 }
 function close(){
  mask.classList.remove('show');
  var r=pickResolve;pickResolve=null;
  if(r)r('');            // 直接关掉 = 不选, 让调用方当作用户取消
 }
 // 供上传流程里的「都不是」调用: 打开选姓名并等用户选完
 window.__openWhoPicker=function(){
  return new Promise(function(res){pickResolve=res;open()});
 };
 // 供冲突弹窗回写身份(选「我是张三」时同步本地记录与右上角徽标)
 window.__setWhoName=function(n){if(n){setCur(n);updateBadge()}};
 function back(){
  if(nameview.style.display!=='none'){renderSurs()}
  else{close()}
 }
 btn.onclick=open;
 nmback.onclick=back;
 if(nmadmin)nmadmin.onclick=function(){
  var a=document.getElementById('admbtn');if(a)a.click();
 };
 mask.onclick=function(e){if(e.target===mask)close()};
 document.addEventListener('keydown',function(e){
  if(e.key==='Escape'&&mask.classList.contains('show'))back();
 });
 updateBadge();
 if(!getCur())setTimeout(open,320);
})();
</script></body></html>""")

def load_beian() -> str:
    return ""

def _site_logo(name):
    """站点标识文件: 放在 data/ 下, 换图只需替换文件, 不用改代码、不用重启。
    文件不存在返回 404(前端 alt 兜底), 不报错。"""
    p = os.path.join(DATA_DIR, name)
    if not os.path.isfile(p):
        abort(404)
    return send_file(p, mimetype="image/png", max_age=86400)


@app.get("/pattern.svg")
def site_pattern():
    """背景纹路(线稿): 放在 data/pattern.svg, 换图只替换文件"""
    p = os.path.join(DATA_DIR, "pattern.svg")
    if not os.path.isfile(p):
        abort(404)
    return send_file(p, mimetype="image/svg+xml", max_age=86400)


def index_html(embed: bool = False) -> str:
    # 不再提供"未分类(根目录)"选项: 必须选择文件夹才能提交;
    # 默认项为不可选中的提示项, 防止绕过界面直接提交到根目录
    folders = list_folders()
    yms = {d: folder_ym(d) for d in folders}
    opts = '<option value="" selected disabled>请选择文件夹</option>'
    _exts = load_folder_exts()
    for d in folders:
        md = deadline_md(d)
        ts = deadline_ts(d)
        closed = folder_closed(d)
        ex = ",".join(_exts.get(d, []))
        suffix = f" · 截止{md}" if md else ""
        attrs = (f' data-deadline="{html.escape(md)}"' if md else "")
        if ts:
            attrs += f' data-deadline-ts="{ts}"'
        if closed:
            attrs += ' data-closed="1"'
        if ex:
            attrs += f' data-ext="{html.escape(ex)}"'
        _dym = deadline_ym(d)
        if _dym:
            attrs += f' data-dl-ym="{_dym}"'
        opts += (f'<option value="{html.escape(d)}" data-ym="{yms[d]}"{attrs}>'
                 f'{html.escape(d + suffix)}</option>')
    # 年/月 筛选: 年 = 实际出现过的年份; 月 = 01..12
    years = sorted({ym[:4] for ym in yms.values() if ym}, reverse=True)
    _now = time.localtime()
    _cy, _cm = str(_now.tm_year), f"{_now.tm_mon:02d}"
    year_opts = '<option value="all">全部</option>' + "".join(
        f'<option value="{y}"{" selected" if y == _cy else ""}>{y}</option>'
        for y in years)
    month_opts = '<option value="all">全部</option>' + "".join(
        f'<option value="{m:02d}"{" selected" if f"{m:02d}" == _cm else ""}>{m}</option>'
        for m in range(1, 13))
    ann = load_announcement()
    if ann:
        announce = ('<div class="glass announce">'
                    '<div class=anrow><span class=anico><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10v4a1 1 0 0 0 1 1h2l5.5 4V5L7 9H5a1 1 0 0 0-1 1Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 6a9 9 0 0 1 0 12"/></svg></span>'
                    '<span class=antext>公告'
                    f'<span class=antime>{html.escape(ann["time"])}</span></span></div>'
                    f'<p>{html.escape(ann["text"])}</p></div>')
    else:
        announce = ""
    cfg = load_config()
    if embed:
        # 管理端内嵌: 背景透明融入管理页, 隐藏页标题/上限提示, 且不做任何客户端限制
        limit_hint = ""
        max_mb_v, max_files_v, admin_mode = "Infinity", "Infinity", "true"
        pick_title, multiple_attr = "点击选择文件（可多选）", " multiple"
        embed_css = ("html,body{background:transparent!important}.orb{display:none!important}"
                     ".admbtn,.admmask,.whoami,.namemask,.sitehead,.siterule,.siteacts{display:none!important}"
                     "body{padding:0!important}h1,.sub{display:none!important}"
                     ".wrap{max-width:100%!important;padding:0!important;margin:0!important}"
                     ".drop small:empty{display:none}")
    else:
        # 同学端: 一次只能上传 1 个文件(不再提供数量设置)
        limit_hint = f"或拖拽文件到此处 · 单个 ≤ {cfg['max_mb']}MB · 一次 1 个"
        max_mb_v, max_files_v, admin_mode = str(cfg["max_mb"]), "1", "false"
        pick_title, multiple_attr = "点击选择文件（一次只能选 1 个）", ""
        embed_css = ""
    return (INDEX_TPL.replace("__FOLDERS__", opts)
            .replace("__YEARS__", year_opts)
            .replace("__MONTHS__", month_opts)
            .replace("__NAMES_JSON__",
                     json.dumps([] if embed else load_roster(),
                                ensure_ascii=False).replace("</", "<\\/"))
            .replace("__BEIAN__", "" if embed else load_beian())
            .replace("__ANNOUNCE__", announce)
            .replace("__LIMIT_HINT__", limit_hint)
            .replace("__PICK_TITLE__", pick_title)
            .replace("__MULTIPLE__", multiple_attr)
            .replace("__MAX_MB__", max_mb_v)
            .replace("__MAX_FILES__", max_files_v)
            .replace("__ADMIN_MODE__", admin_mode)
            .replace("__UPLOAD_TOKEN__", "")
            .replace("__EMBED_CSS__", embed_css))

def upload_pane_parts():
    """把学生上传页拆成 (CSS, HTML, JS), 供管理页原生渲染(不再用 iframe)。
    css : 去掉 body/h1/.sub/.wrap 等会污染管理页的规则
    html: 去掉光斑与标题, 容器换成 #upPane
    js  : 用管理端模式(不限大小/数量), 包进 IIFE 避免与后台脚本变量冲突"""
    page = index_html(embed=True)
    style = page.split("<style>", 1)[1].split("</style>", 1)[0]
    css = style.split(GLASS_CSS, 1)[1] if GLASS_CSS in style else ""
    for pat in (r"body\{[^}]*\}", r"\.wrap\{[^}]*\}", r"h1\{[^}]*\}",
                r"\.sub\{[^}]*\}"):
        css = re.sub(pat, "", css, count=1)
    css = re.sub(r"body\{[^}]*\}\s*\.wrap\{[^}]*\}\s*h1\{[^}]*\}", "", css)
    # 逐条精确移除嵌入样式; 这些规则带 !important, 若残留会污染管理页(例如
    # .wrap{max-width:100%!important} 会把管理页的 780px 限宽顶掉变成通栏)。
    for rule in ("html,body{background:transparent!important}",
                 ".orb{display:none!important}",
                 ".admbtn,.admmask,.whoami,.namemask,.sitehead,.siterule,.siteacts{display:none!important}",
                 "body{padding:0!important}",
                 "h1,.sub{display:none!important}",
                 ".wrap{max-width:100%!important;padding:0!important;margin:0!important}",
                 ".drop small:empty{display:none}"):
        css = css.replace(rule, "")
    pre = page.split("<script>", 1)[0]
    body = pre.split("</style>", 1)[1]
    body = re.sub(r'<div class="orb [abc]"></div>', "", body)
    body = re.sub(r"<header class=sitehead>.*?</header>\s*", "", body, count=1, flags=re.S)
    body = re.sub(r"<div class=siterule></div>\s*", "", body, count=1)
    body = re.sub(r"<div class=paper></div>\s*", "", body, count=1)
    body = re.sub(r"<!--CLS_START-->.*?<!--CLS_END-->\s*", "", body, count=1, flags=re.S)
    body = re.sub(r"<div class=siteacts>.*?</div>\s*", "", body, count=1, flags=re.S)
    body = re.sub(r"<h1>作业提交</h1>\s*<p class=sub>[^<]*</p>", "", body, count=1)
    body = body.replace("<div class=wrap>", '<div id="upPane">', 1)
    js = page.split("<script>", 1)[1].split("</script>", 1)[0]
    js = "<script>(function(){" + js + "})();</script>"
    return css, body, js

@app.get("/")
def index():
    embed = request.args.get("embed") == "1"
    return no_store(Response(index_html(embed=embed), mimetype="text/html"))

@app.post("/upload")
def upload():
    _t0 = time.time()
    if upload_content_length_exceeded():
        abort(413)
    f = request.files.get("file")
    if not f or not f.filename:
        abort(400, "没有文件")
    # 目标文件夹: 必须是已存在的文件夹, 防穿越; 不允许未分类(根目录)
    folder = (request.form.get("folder") or "").strip()[:32]
    if not folder:
        abort(400, "请先选择文件夹")
    folder = safe_name(folder)
    if folder not in list_folders():
        abort(400, "文件夹不存在")
    if not is_admin() and folder_closed(folder):
        abort(403, f"该文件夹已于 {deadline_md(folder)} 截止，不能再上传")
    target = os.path.join(UPLOAD_DIR, folder) if folder else UPLOAD_DIR
    f.seek(0)
    name = safe_name(f.filename)
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if not is_admin():
        _exts = load_folder_exts().get(folder, [])
        if _exts and ext not in [x.lstrip(".") for x in _exts]:
            abort(400, ext_reject_msg(_exts, ext))
    if ext in BLOCKED_EXT:
        abort(400, "不支持的文件类型：." + ext)
    _ok, _real = validate_content(f, ext)
    if not _ok:
        abort(400, content_reject_msg(_real, ext))
    _stem, _ = os.path.splitext(name)
    if ext:
        name = _stem + "." + ext
    path = os.path.join(target, name)
    # replace=1: 上传前弹窗确认过「替换」——删掉该文件夹内属于同一上传人的
    # 所有文件(只按身份, 不看文件名/扩展名), 让新文件顶替, 不再走 (n) 改名
    replace_mode = (request.form.get("replace") or "") == "1"
    # 同学在「你是谁？」里确认的身份: 文件名认不出人时用它兜底命名
    chosen = (request.form.get("chosen") or "").strip()[:32]
    # 诊断用: 请求真正到达服务端就打一行; 若日志里只有"开始"没有"完成",
    # 说明是传输中途断了(网络/休眠/隧道), 而不是服务端处理卡住
    print(f"[upload] 开始 {name} · {request.content_length or '?'} 字节 · "
          f"来自 {request.remote_addr} · replace={int(replace_mode)}", flush=True)
    pairs = load_roster_pairs()
    dups = student_files_in(target, name, pairs, chosen)
    if dups and not replace_mode:
        first = os.path.basename(dups[0])
        return Response(json.dumps({
            "status": "duplicate",
            "new": name,
            "existing": [os.path.basename(x) for x in dups],
            "message": f"你已经在该文件夹上传了「{first}」，请问该新文件要如何处理？"
        }, ensure_ascii=False), status=409, mimetype="application/json")
    if replace_mode:
        for pf in dups:
            try:
                os.remove(pf)
            except OSError:
                pass
    elif os.path.exists(path):
        # 同名一律加 (n) 序号, 绝不覆盖(识别出的同学随后还会被自动规范化学号姓名)
        stem, ext = os.path.splitext(name)
        n = 1
        while os.path.exists(path):
            name = f"{stem}({n}){ext}"
            path = os.path.join(target, name)
            n += 1
    if upload_size_exceeded(f):
        abort(413)
    f.save(path)
    # 自动规范化: 识别出是名单里的谁, 就改成「学号 姓名」标准格式
    # (学号取名单里的, 不信文件名; 认不出/多人混淆/名单无学号时保持原样)
    name = auto_normalize(target, name, chosen)
    print(f"[upload] 完成 {name} · 用时 {time.time() - _t0:.1f}s", flush=True)
    return Response(json.dumps({"status": "uploaded", "name": name,
                                "folder": folder}),
                    mimetype="application/json")

@app.post("/upload/check")
def upload_check():
    """上传前查重(同学端调用, 无需令牌)。
    优先按上传人身份; 服务端没有身份时按「格式化后的文件名」比较。"""
    folder = (request.form.get("folder") or "").strip()[:32]
    if folder:
        folder = safe_name(folder)
        if folder not in list_folders():
            return Response(json.dumps({"dup": False}),
                            mimetype="application/json")
    target = os.path.join(UPLOAD_DIR, folder) if folder else UPLOAD_DIR
    name = safe_name(request.form.get("name") or "")
    if not name:
        return Response(json.dumps({"dup": False}),
                        mimetype="application/json")
    pairs = load_roster_pairs()
    chosen = (request.form.get("chosen") or "").strip()[:32]
    who = identity_of(name, pairs, chosen)
    existing = [os.path.basename(p) for p in student_files_in(target, name, pairs, chosen)]
    return Response(json.dumps({"dup": bool(existing),
                                "student": who[0] if who else "",
                                "existing": existing,
                                "new": name}),
                    mimetype="application/json")

# ---------- 管理页 ----------
ADMIN_TPL = ("<!doctype html><html lang=zh><meta charset=utf-8>\n"
"<meta name=viewport content=\"width=device-width,initial-scale=1\">\n"
"<title>作业管理</title><style>" + GLASS_CSS + """
body{padding:26px 18px 48px}
.wrap{position:relative;z-index:1;max-width:780px;margin:0 auto}
h1{font-size:30px;font-weight:800;margin-bottom:18px;
 background:linear-gradient(120deg,#2b3a67,#5b4b9e 55%,#1f6f8b);
 -webkit-background-clip:text;background-clip:text;color:transparent}
.panel{padding:18px 20px;margin-bottom:18px}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.bar+.bar{margin-top:12px}
.lbl{font-size:14px;color:#5a6a81;font-weight:600}
.tabs{display:flex;gap:10px;margin-bottom:18px;position:relative;z-index:1}
.tab{flex:1;padding:13px 10px;border:none;cursor:pointer;font-family:inherit;font-size:15px;font-weight:700;
 border-radius:14px;color:#5a6a81;background:rgba(255,255,255,.4);border:1px solid rgba(255,255,255,.7);
 transition:.2s;box-shadow:0 3px 10px rgba(31,45,80,.08)}
.tab:hover{background:rgba(255,255,255,.75)}
.subtabs{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;padding:2px 0 10px;margin-bottom:2px}
.subtabs::-webkit-scrollbar{display:none}
.subtab{font:inherit;font-size:12.5px;font-weight:600;white-space:nowrap;cursor:pointer;
 padding:7px 13px;border-radius:99px;border:1px solid rgba(120,140,170,.3);
 background:rgba(255,255,255,.5);color:#6a7890;transition:.16s}
.subtab:hover{color:#3d5580;border-color:rgba(79,124,255,.45)}
.subtab.on{color:#fff;background:linear-gradient(135deg,#4f7cff,#7a5cff);border-color:transparent;
 box-shadow:0 4px 12px rgba(79,124,255,.25)}
.tab.on{color:#fff;background:linear-gradient(135deg,#4f7cff,#7a5cff);border-color:transparent;
 box-shadow:0 8px 22px rgba(79,104,255,.35), inset 0 1px 0 rgba(255,255,255,.4)}
.upframe{width:100%;height:calc(100vh - 215px);min-height:620px;border:none;background:transparent;display:block}

/* ===== 顶部: 标题+两个小图标按钮(公告栏/设置) + 双TAB ===== */
.topbar{display:flex;align-items:center;justify-content:space-between;gap:12px;
 margin-bottom:14px;position:relative;z-index:1}
.topbar h1{margin-bottom:0}
.ticbtns{display:flex;gap:8px;flex-shrink:0}
.ticbtn{width:42px;height:42px;border:none;cursor:pointer;border-radius:12px;font-size:19px;
 color:#3a5bcc;background:rgba(255,255,255,.6);border:1px solid rgba(255,255,255,.85);
 box-shadow:0 3px 10px rgba(31,45,80,.10);transition:.2s;
 display:flex;align-items:center;justify-content:center}
.ticbtn:hover{background:rgba(255,255,255,.85);transform:translateY(-1px)}
.ticbtn:active{transform:translateY(0)}
.ticbtn.on{color:#fff;background:linear-gradient(135deg,#4f7cff,#7a5cff);border-color:transparent;
 box-shadow:0 6px 16px rgba(79,104,255,.35), inset 0 1px 0 rgba(255,255,255,.4)}
.ticbtn .svgico{width:22px;height:22px;vertical-align:0}
.tab .svgico{width:18px;height:18px;vertical-align:-.2em;margin-right:5px}
h3 .svgico{width:19px;height:19px;vertical-align:-.2em;color:#4f6cff;margin-right:6px}
.btn .svgico,.cta .svgico{width:17px;height:17px;vertical-align:-.2em}
.lbl .svgico,.ltitle .svgico{width:16px;height:16px;vertical-align:-.2em;margin-right:5px;color:#4f6cff}
.sub2{font-size:13px;color:#8a97ab;line-height:1.8;margin-bottom:14px}
.panel .sw{margin:10px 0}
.panel .sw label{display:flex;align-items:center;gap:9px;cursor:pointer;
 font-size:14px;font-weight:700;color:#31405e;line-height:1.5}
.panel .sw input{width:18px;height:18px;cursor:pointer;accent-color:#4f7cff;flex-shrink:0}
.panel .sw label:has(input:disabled){opacity:.45;cursor:not-allowed}
.panel .fld{margin:16px 0}
.panel .fld .cap{display:block;font-size:13px;font-weight:700;color:#5a6a81;margin-bottom:7px}
.panel input[type=text],.panel input[type=number],.panel textarea{width:100%;font-family:inherit;
 font-size:14px;padding:11px 13px;border-radius:12px;color:#243049;outline:none;
 border:1.5px solid rgba(120,140,180,.5);background:rgba(255,255,255,.9);
 box-shadow:inset 0 1px 3px rgba(31,45,80,.05);transition:.2s;box-sizing:border-box}
.panel input[type=text]:focus,.panel input[type=number]:focus,.panel textarea:focus{
 border-color:#4f7cff;box-shadow:0 0 0 3px rgba(79,124,255,.16)}
.panel textarea{resize:vertical;min-height:130px;line-height:1.8}
.panel .chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:9px}
.panel .numrow{display:flex;align-items:center;gap:9px}
.panel .numrow input{width:100px;flex-shrink:0;text-align:center}
.panel .numrow .unit{font-size:14px;font-weight:700;color:#31405e}
.panel .numrow .rng{font-size:12.5px;color:#8a97ab}
.panel .popbtns{display:flex;gap:10px;margin-top:8px}
.panel .popbtns .cta{flex:1;text-align:center;justify-content:center;font-size:15px;padding:13px 16px}
.panel .popbtns .btn{flex:1;justify-content:center;text-align:center;font-size:14px;padding:12px 14px}
.panel .note{font-size:12.5px;color:#8a97ab;line-height:1.9;margin-top:14px}
.panel .note b{color:#5a6a81}
.panel .note.clamp{max-height:26px;overflow:hidden;position:relative;margin-bottom:8px}
.panel .note.clamp::after{content:"";position:absolute;left:0;right:0;bottom:0;height:22px;
 background:linear-gradient(rgba(255,255,255,0),rgba(255,255,255,1))}
#tplPrev{color:#31405e;font-weight:700}
@media(max-width:600px){
 .panel .numrow input{width:88px}
}
.fmgr{padding-top:18px;border-top:1px solid rgba(130,150,190,.28);margin-top:30px}
.fmgr>.lbl{display:block;margin-bottom:10px}
.fmgr-btns{display:flex;gap:10px;flex-wrap:wrap}
.fmgr-btns .btn{flex:1;min-width:92px;justify-content:center;text-align:center;padding:12px 10px}
/* 窄屏: 新建/重命名 各占一半, 删除独占一行(破坏性操作不挤在小按钮里) */
@media(max-width:560px){.fmgr-btns{display:grid;grid-template-columns:1fr 1fr;gap:8px}
 .fmgr-btns .btn{min-width:0;width:100%;white-space:nowrap;padding:11px 4px;font-size:13px}
 .fmgr-btns .btn.danger{grid-column:1/-1}}
.fmgr-btns .btn.armed{background:rgba(255,120,100,.22);color:#c0392b;
 border-color:rgba(255,120,100,.5);animation:pulse 1s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.75}}
.stackbtn{display:flex;flex-direction:column;gap:10px}
.stackbtn .btn{justify-content:center;text-align:center;padding:13px 16px;width:100%;box-sizing:border-box}
#noteBtn{margin-top:16px}
.hintbox{margin-top:12px}
.hintbox-text{font-size:12.5px;color:#8a97ab;line-height:1.8;margin-bottom:8px}
textarea{width:100%;font-family:inherit;font-size:14px;line-height:1.7;padding:12px;
 border-radius:12px;border:1px solid rgba(255,255,255,.8);background:rgba(255,255,255,.6);
 color:#243049;outline:none;resize:vertical;box-shadow:inset 0 2px 6px rgba(31,45,80,.06)}
textarea:focus{border-color:rgba(90,124,255,.8);box-shadow:0 0 0 3px rgba(90,124,255,.15)}
h3{font-size:16px;font-weight:700;color:#31405e;margin-bottom:12px}
.range{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.list{padding:0;overflow:hidden}
.lhead{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
 padding:14px 18px;border-bottom:1px solid rgba(255,255,255,.6)}
.ltitle{font-size:15px;font-weight:700;color:#31405e;margin-right:auto}
/* 文件列表：按文件名搜索 */
.lsearch{position:relative;padding:12px 18px 2px}
.lsearch .si{position:absolute;left:30px;top:calc(50% + 5px);transform:translateY(-50%);
 width:16px;height:16px;color:#93a0b5;pointer-events:none}
.lsearch input{width:100%;box-sizing:border-box;font:inherit;font-size:14px;
 padding:10px 38px 10px 36px;border-radius:12px;color:#2b3550;outline:none;
 border:1px solid rgba(120,140,180,.30);background:rgba(255,255,255,.72);
 transition:border-color .16s,box-shadow .16s,background .16s}
.lsearch input::placeholder{color:#9aa6ba}
.lsearch input:focus{border-color:#7d93ff;background:#fff;
 box-shadow:0 0 0 3px rgba(90,124,255,.14)}
.lsearch .fclr{position:absolute;right:26px;top:calc(50% + 5px);transform:translateY(-50%);
 width:22px;height:22px;display:none;align-items:center;justify-content:center;
 padding:0;border:none;border-radius:7px;cursor:pointer;color:#63748e;
 background:rgba(120,140,180,.16)}
.lsearch .fclr:hover{background:rgba(120,140,180,.30);color:#31405e}
.lsearch .fclr .svgico{width:13px;height:13px}
.pill.find{background:rgba(90,124,255,.14);border-color:rgba(90,124,255,.38);color:#3a56b8;
 display:none}
.lbody{max-height:420px;overflow-y:auto;padding:8px}
.lbody::-webkit-scrollbar{width:8px}
.lbody::-webkit-scrollbar-thumb{background:rgba(120,140,180,.35);border-radius:99px}
.row{display:flex;align-items:center;justify-content:space-between;gap:12px;
 padding:13px 16px;border-radius:14px;margin:6px;transition:.2s;
 border:1px solid transparent;background:rgba(255,255,255,.28)}
.row:hover{background:rgba(255,255,255,.65);border-color:rgba(255,255,255,.85);
 box-shadow:0 6px 18px rgba(31,45,80,.10);transform:translateY(-1px)}
.fname{font-weight:600;font-size:15px;word-break:break-all}
.ftag{display:inline-block;font-size:11.5px;font-weight:600;color:#1f6f8b;
 padding:2px 9px;border-radius:99px;margin-left:8px;vertical-align:1px;
 background:rgba(127,227,255,.18);border:1px solid rgba(127,227,255,.45)}
.ftplrow{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-height:26px}
.ftplrow .ftag{margin-left:0}
.ftpltpl{font-size:12.5px;color:#5a6a81}
.ftplxform{margin-left:auto;display:inline-flex}
.ftplx{font:inherit;font-size:11.5px;line-height:1.6;padding:2px 10px;border-radius:99px;
 color:#7b8798;background:rgba(255,255,255,.5);border:1px solid rgba(120,140,170,.28);
 cursor:pointer;transition:.16s}
.ftplx:hover{color:#c0392b;border-color:rgba(192,57,43,.35);background:rgba(255,240,240,.8)}
.ftplx:active{transform:translateY(1px)}
.ftplnone{font-size:12.5px;color:#8a97ab;padding:2px 2px 12px}
.fdelform{display:inline-flex;margin:0}
.fdelform button{font:inherit}
.goform{display:inline-flex;margin:0}
.dlbar{display:flex;flex-direction:column;align-items:stretch;gap:10px;margin:2px 0 12px}
.dlbar .tsel{width:auto;flex:0 0 auto}
.dlbar .tsel select{flex:0 0 auto;width:auto;min-width:150px;max-width:260px}
.dlbar .tsel-ym{width:auto;flex:0 0 auto}
.dlbar .tsel-ym select{flex:0 0 auto;width:auto;min-width:86px}
.dlpickrow{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dlpickrow select,.dlpickrow input[type=date],.dlpickrow input[type=time]{font:inherit;font-size:13px;padding:6px 9px;border-radius:10px;
 border:1.5px solid rgba(120,140,180,.45);background:rgba(255,255,255,.9);
 color:#243049;outline:none;min-width:68px}
.dlpickrow select:focus,.dlpickrow input[type=date]:focus,.dlpickrow input[type=time]:focus{border-color:#4f7cff;box-shadow:0 0 0 3px rgba(79,124,255,.14)}
.dlcur{font-size:12.5px;color:#8a97ab;margin-left:4px;white-space:nowrap}
.dlcur.set{color:#1f6f8b;font-weight:600}
.dlacts{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.dlacts .cta{flex:1;min-width:180px;justify-content:center;text-align:center}
.dlacts .btn{justify-content:center}
.ymhint{display:none;font-size:12.5px;color:#8a97ab;margin:-6px 2px 12px}
.ymhint.show{display:block}
@media(max-width:600px){.ftplxform{margin-left:0}}
.fsub{color:#71809b;font-size:12.5px;margin-top:4px}
.facts{display:flex;gap:8px;flex-shrink:0}
.empty{text-align:center;color:#8a97ab;font-size:14px;padding:34px 0}
.hint{font-weight:400;font-size:12.5px;color:#8a97ab}
@media(max-width:600px){
 body{padding:16px 12px 40px}
 h1{font-size:25px}
 .row{flex-direction:column;align-items:stretch;gap:8px}
 /* 文件名最多两行, 超出省略: 避免把 .docx 拆成两行 */
 .fname{font-size:14px;word-break:normal;overflow-wrap:anywhere;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
 .facts{justify-content:flex-end}
 .facts .btn{flex:1;justify-content:center;padding:12px 0}
 .panel{padding:14px}
 .lbody{max-height:55vh}
 /* 筛选/批量下载表单: 移动端纵向堆叠, 控件全宽对齐 */
 .bar{flex-direction:column;align-items:stretch}
 .bar form{display:flex;flex-direction:column;align-items:stretch;gap:9px}
 .bar form select,.bar form input[type=date]{width:100%}
 .bar form .lbl{margin-bottom:-3px}
 .bar form button{width:100%;justify-content:center}
 .bar>a.btn{justify-content:center;text-align:center;padding:12px 0}
 .range{flex-direction:column;align-items:stretch}
 .range .lbl{margin-bottom:-3px}
 .range input[type=date]{width:100%}
 .range .cta{width:100%;text-align:center}
 .bar>a.cta{width:100%;text-align:center;justify-content:center;padding:12px 0}
}
/* ===== 上传面板(原生渲染, 与学生上传页同源 CSS, 已去掉 body/wrap 等全局规则) ===== */
#upPane{display:flex;flex-direction:column;gap:18px}
#upPane .announce,#upPane .tool,#upPane .flist,#upPane .total,#upPane .acts,#upPane .msg{margin-top:0;margin-bottom:0}
#upPane .tool{padding:18px 20px}
#upPane .drop{padding:34px 20px}
#upPane .announce{padding:16px 20px}
#upPane .drop small:empty{display:none}
__UP_CSS__
</style>
<div class="orb a"></div><div class="orb b"></div><div class="orb c"></div>
<div class=wrap>
<div class=topbar>
 <h1>作业管理</h1>
 <div class=ticbtns>
__CHECK_ICON__
  <button type=button class=ticbtn id=btnAnn title="公告栏"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10v4a1 1 0 0 0 1 1h2l5.5 4V5L7 9H5a1 1 0 0 0-1 1Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 6a9 9 0 0 1 0 12"/></svg></button>
  <button type=button class=ticbtn id=btnCfg title="设置"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/></svg></button>
  <form method=post action=/admin/logout style="display:inline"><button type=submit class=ticbtn title="退出登录" style="border:0;background:none;cursor:pointer"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M15 4.5h3.5a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H15"/><path d="m10 8-4 4 4 4"/><path d="M6 12h9"/></svg></button></form>
 </div>
</div>
<div class=tabs>
 <button type=button class="tab on" id=tabBtnManage><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件管理</button>
 <button type=button class=tab id=tabBtnUpload><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15.5V4.5"/><path d="m7.5 9 4.5-4.5L16.5 9"/><path d="M4.5 16v3a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3"/></svg>上传文件</button>
</div>

<div id=tabManage>
<section class="glass panel">
 <form id=ffilter method=get>
   <div class="tool" style="padding:0;margin:0">
    <span class=tsel><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹</label>
    <select id=ffolder name=folder>
__FOLDER_OPTS__
    </select></span>
    <span class="tsel tsel-ym"><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M8 3.5v4M16 3.5v4M4 10h16"/></svg>年月</label><select id=myf title="按年份筛选文件夹">__MYEARS__</select><select id=mym title="按月份筛选文件夹">__MMONTHS__</select></span>
   </div>
  </form>
 <div class=fmgr>
  <span class=lbl><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹管理（对当前筛选的文件夹生效）</span>
  <div class=fmgr-btns>
   <button type=button class="btn mini" onclick="addFolder()"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14"/><path d="M5 12h14"/></svg>新建文件夹</button>
   <button type=button class="btn mini" onclick="renFolder()"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16.5 4.5a2.1 2.1 0 0 1 3 3L8 19l-4 1 1-4Z"/></svg>重命名</button>
   <button type=button class="btn mini danger" id=delBtn onclick="delFolder()"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 7h15"/><path d="M9.5 7V5.2a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1V7"/><path d="M6.5 7 7.5 20h9L17.5 7"/><path d="M10 11v5"/><path d="M14 11v5"/></svg>删除</button>
  </div>
  <div class=hintbox>
   <p class=hintbox-text id=hbFmgr style="display:none">重命名不影响文件夹内的文件；删除会连同其中所有文件一并删除</p>
   <button type=button class="btn mini" onclick="toggleHb('hbFmgr',this)">展开说明 ▾</button>
  </div>
 </div>
</section>

<section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.5v11"/><path d="m7.5 10.5 4.5 4.5 4.5-4.5"/><path d="M4.5 16v3a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3"/></svg>批量下载（按文件夹打包 ZIP）</h3>
 <form method=get action=/admin/range class=range id=rform>
  <span class=lbl><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹</span>
  <select name=folder id=dfolder>
   <option value="all"__SEL_DL_ALL__>全部文件夹</option>
__DL_FOLDER_OPTS__
  </select>
  <button type=submit class=cta id=rbtn>打包下载 ZIP</button>
 </form>
</section>

<section class="glass list">
 <div class=lhead>
  <span class=ltitle><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3.5H7.5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8Z"/><path d="M14 3.5V8h4.5"/></svg>文件列表</span>
  <span class=pill>共 __N__ 份</span>
  <span class="pill find" id=fcount></span>
  __FOLDER_PILL__
 </div>
 <div class=lsearch>
  <svg class="svgico si" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="6.5"/><path d="M20 20l-3.6-3.6"/></svg>
  <input id=fsrch type=text autocomplete=off spellcheck=false
   placeholder="搜索文件名（不区分大小写，空格分隔多个关键词）">
  <button type=button class=fclr id=fclr title="清空搜索" aria-label="清空搜索"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg></button>
 </div>
 <div class=lbody>
__ROWS__
 </div>
 <div class=empty id=fempty style="display:none"></div>
</section>
</div>
<div id=tabUpload style="display:none">
__UP_BODY__
__UP_JS__
</div>

<div id=tabAnn style="display:none">
 <section class="glass panel">
  <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10v4a1 1 0 0 0 1 1h2l5.5 4V5L7 9H5a1 1 0 0 0-1 1Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 6a9 9 0 0 1 0 12"/></svg>公告栏</h3>
  <p class=sub2>发布后立即显示在同学上传页顶部，支持多行；清空内容再发布 ＝ 撤下公告。</p>
  <form method=post action=/admin/announcement>
   <input type=hidden name=folder value="__CURFOLDER__">
   <div class=fld>
    <span class=cap>公告内容</span>
    <textarea name=text rows=6 maxlength=2000 placeholder="例如：&#10;请于本周五前上传作业，命名格式：学号+姓名&#10;有特殊情况请直接联系学习委员">__ANNOUNCE_TEXT__</textarea>
   </div>
   <div class=popbtns>
    <button type=submit name=action value=publish class=cta><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10v4a1 1 0 0 0 1 1h2l5.5 4V5L7 9H5a1 1 0 0 0-1 1Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 6a9 9 0 0 1 0 12"/></svg>发布 / 更新公告</button>
    <button type=submit name=action value=clear class="btn danger"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 7h15"/><path d="M9.5 7V5.2a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1V7"/><path d="M6.5 7 7.5 20h9L17.5 7"/><path d="M10 11v5"/><path d="M14 11v5"/></svg>撤下公告</button>
   </div>
   <p class=note>当前状态：<b>__ANNOUNCE_STATUS__</b></p>
  </form>
 </section>
</div>

<div id=tabCfg style="display:none">
<div class=subtabs id=subTabs>
 <button type=button class="subtab on" data-sub=basic>基本设置</button>
 <button type=button class="subtab" data-sub=tpl>文件名规则</button>
 <button type=button class="subtab" data-sub=deadline>截止时间</button>
 <button type=button class="subtab" data-sub=ext>格式限制</button>
 <button type=button class="subtab" data-sub=roster>名单与规范</button>
</div>

 <div class=subpage data-sub=basic style="display:block"><section class="glass panel">
  <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/></svg>上传设置</h3>
  <p class=sub2>名单识别用于作业核对与重复提交提示；自动规范化用于上传后按模板改名。关掉开关，管理页对应功能入口随之隐藏。</p>
  <form method=post action=/admin/settings id=cfgform>
   <input type=hidden name=folder value="__CURFOLDER__">
   <div class=sw>
    <label><input type=checkbox name=recognize value=1 id=recOn __RECON__> 启用「名单识别」（作业核对 · 重复提交提示）</label>
   </div>
   <div class=sw>
    <label><input type=checkbox name=normalize value=1 id=normOn __NORMON__> 启用「自动规范化文件名」（按模板改名）</label>
   </div>
   <div class=fld>
    <span class=cap>默认班级（名单里没写班级时使用）</span>
    <input type=text name=class_name value="__CLS__" maxlength=40
     placeholder="如: 2026级计算机班">
   </div>
   <div class=fld>
    <span class=cap>命名模板（全局默认）</span>
    <input type=text name=template id=tpl value="__TPL__" maxlength=120
     placeholder="输入关键字与连接符号, 如: 班级 姓名 学号">
    <div class=chips>
     <button type=button class="btn mini" onclick="insTpl('班级')">＋班级</button>
     <button type=button class="btn mini" onclick="insTpl('姓名')">＋姓名</button>
     <button type=button class="btn mini" onclick="insTpl('学号')">＋学号</button>
     <button type=button class="btn mini" onclick="insTpl('文件名称')">＋文件名称</button>
     <button type=button class="btn mini" onclick="insTpl('日期')">＋日期</button>
    </div>
   </div>
   <div class=fld>
    <span class=cap>上传单个文件大小上限</span>
    <div class=numrow>
     <input type=number name=max_mb min=10 max=2048 value="__MAX_MB_CFG__">
     <span class=unit>MB</span><span class=rng>（10–2048）</span>
    </div>
   </div>
   <button type=submit class=cta style="width:100%;margin-top:6px;text-align:center;justify-content:center">保存设置</button>
   <p class=note id=cfgNote style="display:none">模板里写 <b>班级 / 姓名 / 学号 / 文件名称 / 日期</b> 五个关键字（可增删、自由排序），中间加任意连接符号；<b>日期为当天</b>（年.月.日）；<b>班级</b>取名单里的班级，名单没写就用上面的默认班级。<br><b>实时预览：</b><span id=tplPrev></span><br>关闭开关后：上传保持原名（同名仍自动加 (1) 防覆盖），对应功能入口从管理页隐藏；「作业核对」只受名单识别开关影响。<br>「单个大小」只限制<b>同学端</b>（服务端不限制）；<b>管理端上传不受任何限制</b>。同学端<b>一次只能上传 1 个文件</b>，管理端可多选。</p>
   <button type=button class="btn mini" id=noteBtn onclick="toggleNote()">展开说明 ▾</button>
  </form>
 </section></div>

<div class=subpage data-sub=tpl style="display:none"><section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6.8A2.8 2.8 0 0 1 6.8 4h3.9l9.3 9.3-6.7 6.7L4 10.7Z"/><circle cx="8.6" cy="8.2" r="1.2"/></svg>文件名规则（按文件夹单独设置）</h3>
 <p class=sub2>默认用上面的全局模板。某个文件夹有特殊要求时在这里单独指定，例如马原作业要「班级 姓名 学号」；该文件夹的上传改名、批量规范、核对识别都会按它走。<b>模板留空保存 = 清除该文件夹的规则</b>，回到全局模板。</p>
 <div class=ftpllist style="display:flex;flex-direction:column;gap:6px;margin:2px 0 16px">__FTPL_ROWS__</div>
 <form method=post action=/admin/folder_tpl>
  <input type=hidden name=folder value="__CURFOLDER__">
  <div class=fld>
   <span class=cap>文件夹</span>
   <select name=tpl_folder>__FTPL_OPTS__</select>
  </div>
  <div class=fld>
   <span class=cap>该文件夹使用的模板</span>
   <input type=text name=tpl_value id=tplv maxlength=120
    placeholder="如: 班级 姓名 学号　（留空保存即清除）">
   <div class=chips>
    <button type=button class="btn mini" onclick="insTpl2('班级')">＋班级</button>
    <button type=button class="btn mini" onclick="insTpl2('姓名')">＋姓名</button>
    <button type=button class="btn mini" onclick="insTpl2('学号')">＋学号</button>
    <button type=button class="btn mini" onclick="insTpl2('文件名称')">＋文件名称</button>
    <button type=button class="btn mini" onclick="insTpl2('日期')">＋日期</button>
   </div>
  </div>
  <button type=submit class=cta style="width:100%;margin-top:6px;text-align:center;justify-content:center">保存该文件夹的规则</button>
  <p class=note style="display:block">优先级：<b>文件夹专属模板 &gt; 全局模板</b>。已存在的文件不会自动改名，需要点管理页的「规范文件名」批量处理。</p>
 </form>
</section></div>
<div class=subpage data-sub=deadline style="display:none"><section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>提交截止时间（按文件夹设置）</h3>
 <p class=sub2>和上传页一样选文件夹、按年月筛选；选中后直接设置该文件夹的截止日期和时间（精确到分钟）。超过截止时间后禁止同学上传（管理员不受限）。</p>
 __DEADLINE_ERR__
 <div class=ftpllist id=dlrows>__DEADLINE_ROWS__<div class=ftplnone id=dlrowsEmpty style="display:none">当前年月还没有设置截止时间的文件夹</div></div>
 <form method=post action=/admin/folder_deadline id=dlform>
  <input type=hidden name=folder value="__CURFOLDER__">
  <div class=dlbar>
   <span class=tsel><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹</label><select id=dlfolder name=dl_folder>__DEADLINE_FOLDER_OPTS__</select></span>
   <span class="tsel tsel-ym"><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M8 3.5v4M16 3.5v4M4 10h16"/></svg>年月</label><select id=dlyf>__DEADLINE_YEARS__</select><select id=dlym>__DEADLINE_MONTHS__</select></span>
  </div>
  <p class=ymhint id=dlymhint></p>
  <div class="fld dlpick">
   <span class=cap>截止时间</span>
   <div class=dlpickrow>
    <input type=date id=dldate name=dl_date>
    <input type=time id=dltime name=dl_time step=60>
    <span class=dlcur id=dlcur>当前：未设置</span>
   </div>
  </div>
  <div class=dlacts>
   <button type=submit class=cta>保存这个文件夹的截止时间</button>
   <button type=submit name=action value=clear class="btn danger" onclick="return confirm('清除这个文件夹的截止时间？')">删除截止</button>
  </div>
  <p class=note style="display:block">保存/删除都只影响当前选中的这个文件夹；时间按服务器本地时区（CST）。</p>
 </form>
<script>
(function(){
 var f=document.getElementById('dlfolder'), yf=document.getElementById('dlyf'), ym=document.getElementById('dlym'),
     dateEl=document.getElementById('dldate'), timeEl=document.getElementById('dltime'),
     hint=document.getElementById('dlymhint'), cur=document.getElementById('dlcur');
 if(!f||!yf||!ym||!dateEl||!timeEl)return;
 var src=Array.prototype.slice.call(f.querySelectorAll('option[data-ym]'))
  .map(function(o){return {v:o.value,t:o.textContent,ym:o.dataset.ym||'',dlYm:o.dataset.dlYm||'',dt:o.dataset.dt||''}});
 var now=new Date(), curY=String(now.getFullYear()), curM=('0'+(now.getMonth()+1)).slice(-2), fellBack=false;
 function filterRows(){
  var box=document.getElementById('dlrows'), emp=document.getElementById('dlrowsEmpty');
  if(!box)return;
  var y=yf.value, mm=ym.value, n=0;
  var _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(mm==='all'||v.slice(5,7)===mm)};
  Array.prototype.forEach.call(box.querySelectorAll('.ftplrow'), function(r){
   var q=r.getAttribute('data-ym')||'', dq=r.getAttribute('data-dl-ym')||'';
   var ok=_hit(q)||_hit(dq);
   r.style.display=ok?'':'none';
   if(ok)n++;
  });
  if(emp)emp.style.display=n?'none':'';
 }
 function syncEditor(){
  filterRows();
  var o=f.options[f.selectedIndex], dt=o?(o.dataset.dt||''):'', dpart='', tpart='';
  if(dt){var p=dt.split(' ');dpart=p[0]||'';tpart=p[1]||'23:59'}
  dateEl.value=dpart;
  timeEl.value=tpart||'';
  if(cur){cur.textContent=dt?'当前：截止'+dt:'当前：未设置';cur.classList.toggle('set',!!dt)}
 }
 function render(){
  var y=yf.value,mm=ym.value,prev=f.value;
  var _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(mm==='all'||v.slice(5,7)===mm)};
  var list=src.filter(function(o){
   if(!o.ym)return y==='all'&&mm==='all';
   return _hit(o.ym)||_hit(o.dlYm);
  });
  while(f.firstChild)f.removeChild(f.firstChild);
  var ph=document.createElement('option');ph.value='';ph.disabled=true;ph.selected=true;ph.textContent='请选择文件夹';f.appendChild(ph);
  list.forEach(function(o){var e=document.createElement('option');e.value=o.v;e.textContent=o.t;e.dataset.ym=o.ym;e.dataset.dt=o.dt;f.appendChild(e)});
  f.value=list.some(function(o){return o.v===prev})?prev:'';
  if(hint){
   if(!list.length){hint.textContent='所选年月没有文件夹，请换个年月，或选「全部」';hint.classList.add('show')}
   else if(fellBack){hint.textContent='当前年月暂无文件夹，已显示最近有文件夹的月份';hint.classList.add('show')}
   else {hint.textContent='';hint.classList.remove('show')}
  }
  syncEditor();
  return list.length;
 }
 var _yms=src.map(function(o){return o.ym}).filter(Boolean).sort().reverse();
 yf.value=[].some.call(yf.options,function(o){return o.value===curY})?curY:'all';
 ym.value=curM;
 if(!render()&&_yms.length){yf.value=_yms[0].slice(0,4);ym.value=_yms[0].slice(5,7);render()}
 yf.onchange=ym.onchange=function(){fellBack=false;render()};
 f.onchange=syncEditor;
 syncEditor();
})();
</script>
</section></div>
<div class=subpage data-sub=ext style="display:none"><section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h3.2l2 2h6.8A2.5 2.5 0 0 1 21 9.5v7A2.5 2.5 0 0 1 18.5 19h-12A2.5 2.5 0 0 1 4 16.5Z"/><path d="m9 14 2 2 4-4"/></svg>文件格式限制（按文件夹设置）</h3>
 <p class=sub2>不填 = 不限制。管理员手动输入，每个格式必须带点，多个用逗号分隔，例如 <b>.iso,.png,.pdf,.zip,.mp4</b>。</p>
 __EXT_ERR__
 __EXT_MSG__
 __EXT_WARN__
 <div class=ftpllist id=extrows>__EXT_ROWS__<div class=ftplnone id=extrowsEmpty style="display:none">当前年月还没有设置格式限制的文件夹</div></div>
 <form method=post action=/admin/folder_ext id=extform>
  <input type=hidden name=folder value="__CURFOLDER__">
  <div class=dlbar>
   <span class=tsel><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹</label><select id=extfolder name=ext_folder>__EXT_FOLDER_OPTS__</select></span>
   <span class="tsel tsel-ym"><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M8 3.5v4M16 3.5v4M4 10h16"/></svg>年月</label><select id=extyf>__EXT_YEARS__</select><select id=extym>__EXT_MONTHS__</select></span>
  </div>
  <p class=ymhint id=extymhint></p>
  <div class=fld>
   <span class=cap>允许的扩展名</span>
   <input type=text id=extvalue name=ext_value maxlength=500 placeholder=".png,.jpg,.pdf（留空保存 = 不限制）">
   <span class=dlcur id=extcur>当前：不限制</span>
  </div>
  <div class=dlacts>
   <button type=submit class=cta>保存这个文件夹的格式限制</button>
   <button type=submit name=action value=clear class="btn danger" onclick="return confirm('清除该文件夹的格式限制？')">删除限制</button>
  </div>
  <p class=note style="display:block">保存/删除只影响当前选中的文件夹；未设置时默认不限制。危险的可执行扩展名不允许放行。</p>
 </form>
<script>
(function(){
 var f=document.getElementById('extfolder'), yf=document.getElementById('extyf'), ym=document.getElementById('extym'),
     val=document.getElementById('extvalue'), hint=document.getElementById('extymhint'), cur=document.getElementById('extcur');
 if(!f||!yf||!ym||!val)return;
 var src=Array.prototype.slice.call(f.querySelectorAll('option[data-ym]'))
  .map(function(o){return {v:o.value,t:o.textContent,ym:o.dataset.ym||'',dlYm:o.dataset.dlYm||'',ext:o.dataset.ext||''}});
 var now=new Date(), curY=String(now.getFullYear()), curM=('0'+(now.getMonth()+1)).slice(-2), fellBack=false;
 function filterRows(){
  var box=document.getElementById('extrows'), emp=document.getElementById('extrowsEmpty');
  if(!box)return;
  var y=yf.value, mm=ym.value, n=0;
  var _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(mm==='all'||v.slice(5,7)===mm)};
  Array.prototype.forEach.call(box.querySelectorAll('.ftplrow'), function(r){
   var q=r.getAttribute('data-ym')||'', dq=r.getAttribute('data-dl-ym')||'';
   var ok=_hit(q)||_hit(dq);
   r.style.display=ok?'':'none';
   if(ok)n++;
  });
  if(emp)emp.style.display=n?'none':'';
 }
 function syncEditor(){
  filterRows();
  var o=f.options[f.selectedIndex], ex=o?(o.dataset.ext||''):'';
  val.value=ex;
  if(cur){cur.textContent=ex?'当前：'+ex:'当前：不限制';cur.classList.toggle('set',!!ex)}
 }
 function render(){
  var y=yf.value,mm=ym.value,prev=f.value;
  var _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(mm==='all'||v.slice(5,7)===mm)};
  var list=src.filter(function(o){
   if(!o.ym)return y==='all'&&mm==='all';
   return _hit(o.ym)||_hit(o.dlYm);
  });
  while(f.firstChild)f.removeChild(f.firstChild);
  var ph=document.createElement('option');ph.value='';ph.disabled=true;ph.selected=true;ph.textContent='请选择文件夹';f.appendChild(ph);
  list.forEach(function(o){var e=document.createElement('option');e.value=o.v;e.textContent=o.t;e.dataset.ym=o.ym;e.dataset.ext=o.ext;f.appendChild(e)});
  f.value=list.some(function(o){return o.v===prev})?prev:'';
  if(hint){
   if(!list.length){hint.textContent='所选年月没有文件夹，请换个年月，或选「全部」';hint.classList.add('show')}
   else if(fellBack){hint.textContent='当前年月暂无文件夹，已显示最近有文件夹的月份';hint.classList.add('show')}
   else {hint.textContent='';hint.classList.remove('show')}
  }
  syncEditor();
  return list.length;
 }
 var _yms=src.map(function(o){return o.ym}).filter(Boolean).sort().reverse();
 yf.value=[].some.call(yf.options,function(o){return o.value===curY})?curY:'all';
 ym.value=curM;
 if(!render()&&_yms.length){yf.value=_yms[0].slice(0,4);ym.value=_yms[0].slice(5,7);render()}
 yf.onchange=ym.onchange=function(){fellBack=false;render()};
 f.onchange=syncEditor;
 syncEditor();
})();
</script>
</section></div>
 <div class=subpage data-sub=roster style="display:none"><section class="glass panel">
  <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="4.5" width="12" height="16" rx="2.2"/><path d="M9.5 3.2h5a1.2 1.2 0 0 1 1.2 1.2V6H8.3V4.4a1.2 1.2 0 0 1 1.2-1.2Z"/><path d="M9 10h6"/><path d="M9 13.5h6"/><path d="M9 17h4"/></svg>名单与规范设置</h3>
  <p class=sub2>应交名单：__ROSTER_STATUS__</p>
  <div class=stackbtn>
   <a class="btn" href="/admin/roster?folder=__CURFOLDER__"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16.5 4.5a2.1 2.1 0 0 1 3 3L8 19l-4 1 1-4Z"/></svg>编辑名单</a>
__NORM_BTN__
  </div>
  <p class=hintbox-text style="margin-top:14px">名单用于核对谁交了、识别重复提交；「规范文件名」按上面的命名模板批量改名历史文件，识别不出身份的文件不会动。</p>
 </section></div>
</div>

</div>
__WARN__
<script>
const ffolder=document.getElementById('ffolder');
// 文件夹变化即自动筛选。
// _rendering 期间禁止提交: render() 会清空并重建下拉选项, 部分浏览器(移动端 Edge)
// 在选中的 option 被移除时会派发 change, 进而 submit -> 整页重载 -> 再 render ->
// 再 change ... 形成无限重载(表现为"一直闪一直卡")。加标志彻底断开这条链。
let _rendering=false;
ffolder.onchange=()=>{ if(_rendering)return; document.getElementById('ffilter').submit(); };
// 按「年月」筛选文件夹下拉: 只缩小候选; 若当前选中的文件夹被过滤掉, 退回「全部」并提交
(function(){
 const fy=document.getElementById('myf'),fm=document.getElementById('mym');
 if(!fy||!fm)return;
 const targets=['ffolder','dfolder'].map(function(id){return document.getElementById(id)})
   .filter(Boolean);
 if(!targets.length)return;
 const cache={};
 targets.forEach(function(s){
  cache[s.id]=Array.prototype.slice.call(s.querySelectorAll('option'))
   .map(function(o){return {v:o.value,t:o.textContent,ym:o.dataset.ym||'',dlYm:o.dataset.dlYm||'',fixed:!o.dataset.ym}});
 });
 function render(){
  _rendering=true;
  const y=fy.value,m=fm.value;
  targets.forEach(function(s){
   const keep=s.value;
   const _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(m==='all'||v.slice(5,7)===m)};
   const list=cache[s.id].filter(function(o){
    if(o.fixed)return true;
    return _hit(o.ym)||_hit(o.dlYm);
   });
   while(s.firstChild)s.removeChild(s.firstChild);
   list.forEach(function(o){
    const e=document.createElement('option');
    e.value=o.v;e.textContent=o.t;
    if(o.ym)e.dataset.ym=o.ym;
    s.appendChild(e);
   });
   s.value=list.some(function(o){return o.v===keep})?keep:(list[0]?list[0].v:'all');
   // 不再自动提交: 原实现在"当前选中的文件夹被年月过滤掉"时会 submit 整页,
   // 与上面的 change 一起可能形成重载死循环。现在只同步下拉显示, 由用户主动选择时再提交。
  });
  _rendering=false;
 }
 fy.onchange=fm.onchange=render;
 // 默认落在「当前年 + 当前月」; 当月确实没有文件夹时, 退到"最近一个有文件夹的年月"
 // (不再退回「全部」——那样各月份的文件夹会混在一起, 看不出当月的)
 var now=new Date(),curY=String(now.getFullYear()),
     curM=('0'+(now.getMonth()+1)).slice(-2);
 var _tgt=document.getElementById('ffolder');
 var _yms=_tgt?[].map.call(_tgt.options,function(o){return o.dataset.ym||''}).filter(Boolean).sort().reverse():[];
 fy.value=[].some.call(fy.options,function(o){return o.value===curY})?curY:'all';
 fm.value=curM;
 render();
 if(_yms.length&&!(_yms.some(function(y){return y.slice(0,4)===fy.value&&y.slice(5,7)===fm.value}))){
  fy.value=_yms[0].slice(0,4);fm.value=_yms[0].slice(5,7);render();
 }
})();
// 状态变更统一走 POST 表单: 跨站链接无法触发(SameSite=Lax cookie 不随跨站 POST 发送)
function postGo(url,params){
 const f=document.createElement('form');f.method='post';f.action=url;
 Object.keys(params||{}).forEach(function(k){
  const i=document.createElement('input');i.type='hidden';i.name=k;i.value=params[k];f.appendChild(i);});
 document.body.appendChild(f);f.submit();}
function goBack(act,name){
 postGo('/admin/folder/'+act,{folder:ffolder.value,name:name||''});}
function addFolder(){const n=prompt('新文件夹名称：');
 if(n&&n.trim())goBack('add',n.trim());}
function renFolder(){const f=ffolder.value;
 if(f==='all'||f==='__root__'){alert('请先在筛选中选择要重命名的具体文件夹');return;}
 const n=prompt('把文件夹「'+f+'」重命名为：',f);
 if(!n||!n.trim()||n.trim()===f)return;
 postGo('/admin/folder/rename',{name:f,new:n.trim(),folder:f});}
const TRASH_ICO='<svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 7h15"/><path d="M9.5 7V5.2a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1V7"/><path d="M6.5 7 7.5 20h9L17.5 7"/><path d="M10 11v5"/><path d="M14 11v5"/></svg>';
const WARN_ICO='<svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.5 2.8 20h18.4Z"/><path d="M12 10v4"/><path d="M12 17.2v.1"/></svg>';
let delArm=false,delT=null;
function delFolder(){
 const f=ffolder.value;
 if(f==='all'||f==='__root__'){alert('请先在筛选中选择要删除的具体文件夹');return;}
 const b=document.getElementById('delBtn');
 if(!delArm){  // 第一步: 只进入待确认状态, 不删任何东西
  delArm=true;b.innerHTML=WARN_ICO+'再点一次确认';b.classList.add('armed');
  delT=setTimeout(()=>{delArm=false;b.innerHTML=TRASH_ICO+'删除';b.classList.remove('armed');},3000);
  return;}
 clearTimeout(delT);delArm=false;b.innerHTML=TRASH_ICO+'删除';b.classList.remove('armed');
 // 第二步: 再弹窗确认(显示文件夹名, 防删错)
 if(confirm('删除文件夹「'+f+'」会连同其中所有文件一并删除，确定？'))goBack('delete',f);
}
// 提示说明 展开/缩回(通用): 折叠时完全隐藏文字, 只露按钮
function toggleHb(id,btn){
 const t=document.getElementById(id);
 const show=(t.style.display==='none');
 t.style.display=show?'block':'none';
 btn.textContent=show?'缩回说明 ▴':'展开说明 ▾';
}
// 批量下载: 先 fetch 预检, 无文件就在当前页弹窗(不跳转不白屏), 有文件才触发下载
const rform=document.getElementById('rform'),rbtn=document.getElementById('rbtn');
rform.onsubmit=e=>{
 e.preventDefault();
 const q=new URLSearchParams(new FormData(rform)).toString();
 rbtn.disabled=true;
 fetch('/admin/zipcheck?'+q).then(r=>r.json()).then(d=>{
  rbtn.disabled=false;
  if(d.total===0){alert(d.msg||'该文件夹下没有文件，未执行下载。');}
  else if(d.total<0){alert(d.msg||'参数错误');}
  else{location.href='/admin/range?'+q;}
 }).catch(()=>{rbtn.disabled=false;
  alert('网络异常，无法确认文件数量，请重试');});
};
// 设置页二级 TAB
const subTabs=document.getElementById('subTabs');
let lastSub='basic';
function showSub(n){
 lastSub=n;
 if(subTabs)Array.prototype.forEach.call(subTabs.querySelectorAll('.subtab'),function(b){
  b.classList.toggle('on',b.getAttribute('data-sub')===n);
 });
 Array.prototype.forEach.call(document.querySelectorAll('.subpage'),function(p){
  p.style.display=(p.getAttribute('data-sub')===n)?'block':'none';
 });
}
if(subTabs)Array.prototype.forEach.call(subTabs.querySelectorAll('.subtab'),function(b){
 b.onclick=function(){showSub(b.getAttribute('data-sub'))};
});
// 页面切换: TAB(文件管理/上传文件) + 标题右侧小按钮(公告栏/设置), 全部切页
const tabManage=document.getElementById('tabManage'),tabUpload=document.getElementById('tabUpload'),
 tabAnn=document.getElementById('tabAnn'),tabCfg=document.getElementById('tabCfg'),
 bM=document.getElementById('tabBtnManage'),bU=document.getElementById('tabBtnUpload'),
 btnAnn=document.getElementById('btnAnn'),btnCfg=document.getElementById('btnCfg');
// 局部刷新文件列表: fetch 当前页 -> 只替换 #tabManage 内容, 失败静默保留旧内容。
// 原来的 location.reload() 在弱网/断网时会跳断网页并反复重载, 表现为"一直闪一直卡"。
function showTab(w){
 const pages={manage:tabManage,upload:tabUpload,ann:tabAnn,cfg:tabCfg};
 for(const k in pages){pages[k].style.display=(k===w)?'block':'none';}
 if(w==='cfg')showSub(lastSub);
 bM.classList.toggle('on',w==='manage');
 bU.classList.toggle('on',w==='upload');
 btnAnn.classList.toggle('on',w==='ann');
 btnCfg.classList.toggle('on',w==='cfg');
 // 切回文件管理只改变显示, 不发起网络请求(避免任何刷新循环)
}
bM.onclick=()=>showTab('manage');
bU.onclick=()=>showTab('upload');
btnAnn.onclick=()=>showTab('ann');
btnCfg.onclick=()=>showTab('cfg');
// 设置页: 名单识别关 → 自动规范化 checkbox 禁用(规范化依赖识别)
const recOn=document.getElementById('recOn'),normOn=document.getElementById('normOn');
if(recOn&&normOn){
 const syncNorm=()=>{normOn.disabled=!recOn.checked;};
 recOn.onchange=syncNorm;syncNorm();
}
// 说明文字 展开/缩回
function toggleNote(){
 const n=document.getElementById('cfgNote'),b=document.getElementById('noteBtn');
 const show=(n.style.display==='none');
 n.style.display=show?'block':'none';
 b.textContent=show?'缩回说明 ▴':'展开说明 ▾';
}


// 命名模板: 元素快捷插入 + 实时预览(与服务端 render_template 逻辑一致)
const tplIn=document.getElementById('tpl'),tplPrev=document.getElementById('tplPrev');
function insTpl(k){tplIn.value+=k;updTpl();tplIn.focus();}
function insTpl2(k){var el=document.getElementById('tplv');if(el){el.value+=k;el.focus();}}
function updTpl(){
 const d=new Date();
 const today=d.getFullYear()+'.'+(d.getMonth()+1)+'.'+d.getDate();
 const s=(tplIn.value||'').replace(/文件名称/g,'example')
  .replace(/班级/g,'2026级计算机班').replace(/姓名/g,'张三')
  .replace(/学号/g,'20260000000001').replace(/日期/g,today);
 tplPrev.textContent=s||'(模板为空)';
}
if(tplIn){tplIn.oninput=updTpl;updTpl();}

// 文件列表：按文件名即时筛选（纯前端，不请求服务器）
// 规则：不区分大小写；空格分隔多个关键词时需全部命中（AND）；Esc 或 × 清空
// 抽成具名函数: 局部刷新替换 DOM 后需重新绑定一次
window.__initFileSearch=function(){
 const inp=document.getElementById('fsrch'),clr=document.getElementById('fclr'),
  body=document.querySelector('.lbody'),cnt=document.getElementById('fcount'),
  emp=document.getElementById('fempty');
 if(!inp||!body)return;
 const rows=[].slice.call(body.querySelectorAll('.row'));
 rows.forEach(r=>{r.dataset.q=(r.getAttribute('data-fn')||'').toLowerCase();});
 if(!rows.length){const box=inp.closest('.lsearch');if(box)box.style.display='none';return;}
 function apply(){
  const raw=inp.value.trim(),q=raw.toLowerCase();
  clr.style.display=q?'flex':'none';
  if(!q){
   rows.forEach(r=>r.style.display='');
   cnt.style.display='none';emp.style.display='none';
   body.style.display='';
   return;
  }
  const toks=q.split(/\\s+/).filter(Boolean);
  let n=0;
  rows.forEach(r=>{
   const hit=toks.every(t=>r.dataset.q.indexOf(t)>=0);
   r.style.display=hit?'':'none';
   if(hit)n++;
  });
  cnt.textContent='匹配 '+n+' 份';
  cnt.style.display='inline-block';
  body.style.display=n?'':'none';
  emp.style.display=n?'none':'block';
  if(!n){emp.textContent='没有文件名包含「'+raw+'」的文件';}
 }
 inp.addEventListener('input',apply);
 inp.addEventListener('keydown',e=>{
  if(e.key==='Escape'){inp.value='';apply();inp.blur();}
 });
 clr.addEventListener('click',()=>{inp.value='';apply();inp.focus();});
};
window.__initFileSearch();
</script>
</body></html>""")

# ---------- 应交名单编辑页 ----------
ROSTER_TPL = ("<!doctype html><html lang=zh><meta charset=utf-8>\n"
"<meta name=viewport content=\"width=device-width,initial-scale=1\">\n"
"<title>应交名单</title><style>" + GLASS_CSS + """
body{padding:26px 18px 48px}
.wrap{position:relative;z-index:1;max-width:640px;margin:0 auto}
h1{font-size:30px;font-weight:800;margin-bottom:6px;
 background:linear-gradient(120deg,#2b3a67,#5b4b9e 55%,#1f6f8b);
 -webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:#5a6a81;font-size:14px;margin-bottom:18px}
.sub b{color:#31405e}
.panel{padding:18px 20px;margin-bottom:16px}
textarea{width:100%;font-family:inherit;font-size:15px;line-height:1.9;padding:14px;
 border-radius:14px;border:1px solid rgba(255,255,255,.8);background:rgba(255,255,255,.6);
 color:#243049;outline:none;resize:vertical;min-height:300px;
 box-shadow:inset 0 2px 6px rgba(31,45,80,.06)}
textarea:focus{border-color:rgba(90,124,255,.8);box-shadow:0 0 0 3px rgba(90,124,255,.15)}
.acts{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.hint{font-size:13px;color:#8a97ab;line-height:1.9;margin-top:14px}
.hint b{color:#5a6a81}
@media(max-width:600px){
 body{padding:16px 12px 40px}
 h1{font-size:25px}
 .acts .cta{flex:1;text-align:center;justify-content:center}
 .acts .btn{flex:1;justify-content:center;text-align:center}
}
</style>
<div class="orb a"></div><div class="orb b"></div><div class="orb c"></div>
<div class=wrap>
<h1>应交名单</h1>
<p class=sub>当前名单共 <b>__CNT__</b> 人，其中 <b>__IDCNT__</b> 人有学号 · 每行一个同学，格式「姓名 学号」或「学号 姓名」</p>
<form method=post action=/admin/roster>
 <input type=hidden name=folder value="__FOLDER__">
 <div class="glass panel"><textarea name=names placeholder="每行一个同学，例如：&#10;张三 20260000000001&#10;20260000000002 李四">__NAMES__</textarea></div>
 <div class=acts>
  <button type=submit class=cta>💾 保存名单</button>
  <a class=btn href="/admin?__BACK__">← 返回管理页</a>
 </div>
 <p class=hint><b>为什么需要学号：</b>上传的文件会被自动识别是谁交的（按姓名匹配），然后重命名为「学号 姓名」的标准格式——学号从这份名单里取，所以同学文件名里学号写错都能自动纠正。<b>只有姓名没有学号时，自动重命名不启用</b>（核对功能不受影响）。<br><b>核对规则：</b>点「开始核对」后，系统按当前筛选的文件夹把每个文件名与名单比对。同学们的命名是「学号 + 姓名」，分隔符不限（连写、空格、+、_ 都认）。系统先精确比对姓名部分，比对不上的再用「姓名是否出现在文件名里」兜底；两种都没匹配上的文件会列入「无法识别」，由你人工确认。</p>
</form>
</div>
</body></html>""")

# ---------- 作业核对报告页 ----------
CHECK_TPL = ("<!doctype html><html lang=zh><meta charset=utf-8>\n"
"<meta name=viewport content=\"width=device-width,initial-scale=1\">\n"
"<title>作业核对报告</title><style>" + GLASS_CSS + """
body{padding:26px 18px 48px}
.wrap{position:relative;z-index:1;max-width:780px;margin:0 auto}
h1{font-size:30px;font-weight:800;margin-bottom:6px;
 background:linear-gradient(120deg,#2b3a67,#5b4b9e 55%,#1f6f8b);
 -webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:#5a6a81;font-size:14px;margin-bottom:18px;line-height:1.7}
.panel{padding:18px 20px;margin-bottom:18px}
h3{font-size:16px;font-weight:700;color:#31405e;margin-bottom:12px}
.stat{display:flex;gap:28px;flex-wrap:wrap}
.stat .num{font-size:32px;font-weight:800;line-height:1.1}
.stat .cap{font-size:13px;color:#71809b;margin-top:3px}
.bar2{height:10px;border-radius:99px;background:rgba(120,140,180,.18);overflow:hidden;margin-top:14px}
.bar2>i{display:block;height:100%;border-radius:99px;
 background:linear-gradient(90deg,#2e7d5b,#6fd39c)}
.miss{display:flex;flex-wrap:wrap;gap:9px}
.mtag{font-weight:700;font-size:14.5px;color:#c0392b;padding:8px 15px;border-radius:12px;
 background:rgba(255,120,100,.12);border:1px solid rgba(255,120,100,.4)}
.okrow{display:flex;justify-content:space-between;align-items:center;gap:12px;
 padding:11px 15px;border-radius:12px;margin:6px;
 background:rgba(46,125,91,.07);border:1px solid rgba(46,125,91,.18)}
.okrow.multi{background:rgba(255,190,80,.10);border-color:rgba(255,190,80,.45)}
.okrow .nm{font-weight:700;font-size:14.5px}
.okrow .cnt{font-size:12px;color:#71809b;font-weight:600;margin-left:6px}
.okrow .fl{font-size:12.5px;color:#71809b;word-break:break-all;text-align:right;max-width:55%}
.unkrow{display:flex;justify-content:space-between;gap:10px;align-items:center;
 padding:10px 15px;border-radius:12px;margin:6px;
 background:rgba(255,255,255,.3);border:1px solid rgba(255,255,255,.6)}
.unkrow .fn{font-size:13.5px;font-weight:600;word-break:break-all}
.ftag{display:inline-block;font-size:11.5px;font-weight:600;color:#1f6f8b;
 padding:2px 9px;border-radius:99px;flex-shrink:0;
 background:rgba(127,227,255,.18);border:1px solid rgba(127,227,255,.45)}
.allok{text-align:center;font-weight:700;font-size:15px;padding:16px 0}
.allok.g{color:#2e7d5b}.allok.b{color:#3a5bcc}
.foot{font-size:12.5px;color:#8a97ab;line-height:1.8;margin-top:6px}
.backtop{position:fixed;top:16px;right:16px;z-index:30;
 display:inline-flex;align-items:center;gap:6px;box-shadow:0 6px 18px rgba(31,45,80,.18)}
.cfilter{display:flex;align-items:center;gap:10px;margin-bottom:18px;flex-wrap:wrap}
.cfilter .lbl{font-size:13px;font-weight:700;color:#5a6a81}
.cfilter select{min-width:200px;max-width:100%;font-size:14px}
.cfilter #cyf,.cfilter #cym{min-width:0;width:88px;flex:0 0 auto}
.cfilter .btn{flex:0 0 auto;white-space:nowrap}
/* 免交名单 */
.exchips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px}
.exchip{font-weight:700;font-size:13.5px;color:#6b5414;padding:6px 12px;border-radius:10px;
 background:rgba(255,190,80,.16);border:1px solid rgba(255,190,80,.45)}
.exnone{font-size:13px;color:#8a97ab}
.exwrap summary{cursor:pointer;font-size:13.5px;font-weight:700;color:#3a56b8;
 padding:7px 0;user-select:none}
.exwrap summary:hover{color:#28409a}
.exgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));
 gap:6px;margin:10px 0 14px}
.exchk{display:flex;align-items:center;gap:7px;font-size:13.5px;padding:8px 10px;
 border-radius:10px;cursor:pointer;background:rgba(255,255,255,.45);
 border:1px solid rgba(255,255,255,.75);transition:.15s}
.exchk:hover{background:#fff}
.exchk input{width:15px;height:15px;accent-color:#4f7cff;flex-shrink:0}
.exchk:has(input:checked){background:rgba(255,190,80,.18);border-color:rgba(255,190,80,.55)}
.exbtns{display:flex;gap:10px}
.exbadge{color:#8a6d1a;background:rgba(255,190,80,.18);border:1px solid rgba(255,190,80,.45);
 padding:1px 7px;border-radius:99px}
.okrow.exempted{background:rgba(255,190,80,.08);border-color:rgba(255,190,80,.35)}
@media(max-width:600px){
 body{padding:16px 12px 40px}
 h1{font-size:25px}
 .okrow{flex-direction:column;align-items:flex-start;gap:4px}
 .okrow .fl{text-align:left;max-width:100%}
 .unkrow{flex-direction:column;align-items:flex-start;gap:4px}
 .stat{gap:20px}
}
</style>
<div class="orb a"></div><div class="orb b"></div><div class="orb c"></div>
<div class=wrap>
<a class="btn backtop" href="/admin?__BACK__">← 返回管理页</a>
<h1>作业核对报告</h1>
<p class=sub>核对范围：__SCOPE____NOTE__</p>
<div class=cfilter>
 <span class=lbl>文件夹</span>
 <select id=cfolder onchange="location='/admin/check?folder='+encodeURIComponent(this.value)">__FOLDER_OPTS__</select>
 <select id=cyf title="按年份筛选文件夹">__MYEARS__</select>
 <select id=cym title="按月份筛选文件夹">__MMONTHS__</select>
 <a class="btn" href="__EXPORT_URL__" title="导出 xlsx 统计表">导出统计表</a>
</div>
<script>
(function(){
 var fy=document.getElementById('cyf'),fm=document.getElementById('cym'),
     sel=document.getElementById('cfolder');
 if(!fy||!fm||!sel)return;
 var src=Array.prototype.slice.call(sel.querySelectorAll('option[data-ym]'))
  .map(function(o){return {v:o.value,t:o.textContent,ym:o.dataset.ym||'',dlYm:o.dataset.dlYm||''}});
 if(!src.length)return;
 function go(v){location='/admin/check?folder='+encodeURIComponent(v)}
 function render(){
  var y=fy.value,m=fm.value,keep=sel.value;
  var _hit=function(v){return !!v&&(y==='all'||v.slice(0,4)===y)&&(m==='all'||v.slice(5,7)===m)};
  var list=src.filter(function(o){ return _hit(o.ym)||_hit(o.dlYm); });
  if(!list.length)return;
  while(sel.firstChild)sel.removeChild(sel.firstChild);
  list.forEach(function(o){
   var e=document.createElement('option');
   e.value=o.v;e.textContent=o.t;e.dataset.ym=o.ym;
   if(o.dlYm)e.dataset.dlYm=o.dlYm;   // 重建时保留, 否则切换一次筛选后跨月判断就丢了
   sel.appendChild(e);
  });
  var stillOk=list.some(function(o){return o.v===keep});
  sel.value=stillOk?keep:list[0].v;
  if(!stillOk)go(sel.value);
 }
 fy.onchange=fm.onchange=render;
 // 默认: 有具体文件夹就对齐它所在年月, 否则当前年月; 该年月没有文件夹则退回全部
 var now=new Date(),curY=String(now.getFullYear()),curM=('0'+(now.getMonth()+1)).slice(-2);
 var curOpt=sel.options[sel.selectedIndex],curYm=curOpt?(curOpt.dataset.ym||''):'';
 if(curYm){fy.value=curYm.slice(0,4);fm.value=curYm.slice(5,7)}
 else{fy.value=[].some.call(fy.options,function(o){return o.value===curY})?curY:'all';fm.value=curM}
 var hasCur=src.some(function(o){
  return (fy.value==='all'||o.ym.slice(0,4)===fy.value)&&
         (fm.value==='all'||o.ym.slice(5,7)===fm.value);
 });
 if(!hasCur){fy.value='all';fm.value='all'}
 render();
})();
</script>

<section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 20h18"/><path d="M6 20v-6"/><path d="M11 20V8"/><path d="M16 20v-9"/></svg>总览</h3>
 <div class=stat>
  <div><div class=num>__N__</div><div class=cap>应交人数</div></div>
  <div><div class=num style="color:#2e7d5b">__OK__</div><div class=cap>已交</div></div>
  <div><div class=num style="color:#c0392b">__MISS__</div><div class=cap>未交</div></div>
  __EXSTAT__
 </div>
 <div class=bar2><i style="width:__PCT__%"></i></div>
</section>

<section class="glass panel">
 <h3><svg class=svgico style="color:#b8860b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M8 12h8"/></svg>免交名单（__EXCNT__ 人）</h3>
 <p class=foot>被设为免交的同学<b>不计入「应交 / 未交」</b>。<b>只对当前文件夹生效</b>，保存后长期有效（重启不会丢）。</p>
 <div class=exchips>__EXCHIPS__</div>
 <details class=exwrap>
  <summary>编辑免交名单（勾选后保存）</summary>
  <form method=post action=/admin/exempt>
   <input type=hidden name=folder value="__CURFOLDER__">
   <div class=exgrid>__EXCHECKS__</div>
   <div class=exbtns><button class=cta type=submit>保存免交名单</button></div>
  </form>
 </details>
</section>

<section class="glass panel">
 <h3><svg class=svgico style="color:#c0392b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="m9 9 6 6"/><path d="m15 9-6 6"/></svg>未交名单（__MISS__ 人）</h3>
 __MISSBOX__
</section>

<section class="glass panel">
 <h3><svg class=svgico style="color:#2e7d5b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="m8.5 12 2.4 2.4 4.6-5"/></svg>已交明细（__OK__ 人）</h3>
 __OKBOX__
</section>

<section class="glass panel">
 <h3><svg class=svgico style="color:#b8860b" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.5 2.8 20h18.4Z"/><path d="M12 10v4"/><path d="M12 17.2v.1"/></svg>无法识别的文件（__UNK__ 个）</h3>
 __UNKBOX__
 <p class=foot>无法识别 = 文件名里匹配不到任何名单姓名，可能是文件名漏写名字、写错名字，或名单外的人传的——需要你人工确认。</p>
</section>

</div>
</body></html>""")

# ---------- 文件名规范化预览页 ----------
NORMALIZE_TPL = ("<!doctype html><html lang=zh><meta charset=utf-8>\n"
"<meta name=viewport content=\"width=device-width,initial-scale=1\">\n"
"<title>规范文件名</title><style>" + GLASS_CSS + """
body{padding:26px 18px 48px}
.wrap{position:relative;z-index:1;max-width:780px;margin:0 auto}
h1{font-size:30px;font-weight:800;margin-bottom:6px;
 background:linear-gradient(120deg,#2b3a67,#5b4b9e 55%,#1f6f8b);
 -webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:#5a6a81;font-size:14px;margin-bottom:18px;line-height:1.7}
.panel{padding:18px 20px;margin-bottom:18px}
.tool{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:13px 16px;margin-bottom:14px}
.tsel{display:flex;align-items:center;gap:8px;flex:1 1 240px;min-width:0}
.tsel label{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.tsel select{min-width:0}
.tsel-ym{flex:0 0 auto}
.tsel-ym select{flex:0 0 auto;min-width:86px;width:auto}
.ymhint{display:none;font-size:12.5px;color:#8a97ab;margin:-6px 2px 12px}
.ymhint.show{display:block}
h3{font-size:16px;font-weight:700;color:#31405e;margin-bottom:12px}
.nrow{display:flex;align-items:center;gap:10px;padding:11px 14px;border-radius:12px;margin:6px;
 background:rgba(46,125,91,.06);border:1px solid rgba(46,125,91,.18);flex-wrap:wrap}
.nrow .old{font-size:13px;color:#8a97ab;word-break:break-all;text-decoration:line-through}
.nrow .arrow{color:#2e7d5b;font-weight:800;flex-shrink:0}
.nrow .new{font-size:13.5px;font-weight:700;color:#243049;word-break:break-all}
.srow{padding:9px 14px;border-radius:12px;margin:5px;
 background:rgba(255,255,255,.3);border:1px solid rgba(255,255,255,.6);
 font-size:13px;color:#5a6a81;word-break:break-all}
.srow .rsn{font-size:12px;color:#a5b0c2;margin-left:8px}
.stat{display:flex;gap:22px;flex-wrap:wrap;margin-bottom:12px}
.stat .num{font-size:26px;font-weight:800}
.stat .cap{font-size:12.5px;color:#71809b;margin-top:2px}
.allok{text-align:center;font-weight:700;font-size:15px;padding:16px 0;color:#2e7d5b}
.warnbox{background:rgba(255,190,80,.10);border:1px solid rgba(255,190,80,.45);
 border-radius:14px;padding:14px 16px;font-size:13.5px;color:#8a6d1a;line-height:1.8;margin-bottom:18px}
.acts{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
@media(max-width:600px){
 body{padding:16px 12px 40px}
 h1{font-size:25px}
 .nrow{flex-direction:column;align-items:flex-start;gap:4px}
 .acts .cta{flex:1;text-align:center;justify-content:center}
 .acts .btn{flex:1;justify-content:center;text-align:center}
}
</style>
<div class="orb a"></div><div class="orb b"></div><div class="orb c"></div>
<div class=wrap>
<h1>规范文件名</h1>
<p class=sub>__SCOPE____NOTE__</p>
<div class="glass tool">
 <span class=tsel><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l2 2h6.4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2Z"/></svg>文件夹</label><select id=nfolder onchange="location='/admin/normalize?folder='+encodeURIComponent(this.value)">__FOLDER_OPTS__</select></span>
 <span class="tsel tsel-ym"><label><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M8 3.5v4M16 3.5v4M4 10h16"/></svg>年月</label><select id=nyf title="按年份筛选文件夹">__MYEARS__</select><select id=nym title="按月份筛选文件夹">__MMONTHS__</select></span>
</div>
<p class=ymhint id=ymhint></p>
__WARNBOX__
<section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 20h18"/><path d="M6 20v-6"/><path d="M11 20V8"/><path d="M16 20v-9"/></svg>总览</h3>
 <div class=stat>
  <div><div class=num>__NREN__</div><div class=cap>将重命名</div></div>
  <div><div class=num style="color:#8a97ab">__NSKIP__</div><div class=cap>保持不变</div></div>
 </div>
</section>
<section class="glass panel">
 <h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16.5 4.5a2.1 2.1 0 0 1 3 3L8 19l-4 1 1-4Z"/></svg>重命名清单（__NREN__ 个）</h3>
 __RENBOX__
</section>
__SKIPSEC__
<div class=acts>
 __GOBTN__
 <a class=btn href="/admin?__BACK__">← 返回管理页</a>
</div>
</div>
<script>
(function(){
 var fy=document.getElementById('nyf'),fm=document.getElementById('nym'),
     sel=document.getElementById('nfolder'),hint=document.getElementById('ymhint');
 if(!fy||!fm||!sel)return;
 var src=Array.prototype.slice.call(sel.querySelectorAll('option')).map(function(o){
  return {v:o.value,t:o.textContent,ym:o.dataset.ym||''};
 });
 var fixed=src.filter(function(o){return !o.ym});
 var dyn=src.filter(function(o){return o.ym});
 if(!dyn.length)return;
 var now=new Date(),curY=String(now.getFullYear()),
     curM=('0'+(now.getMonth()+1)).slice(-2);
 function render(){
  var y=fy.value,m=fm.value,keep=sel.value;
  var list=fixed.concat(dyn.filter(function(o){
   if(y!=='all'&&o.ym.slice(0,4)!==y)return false;
   if(m!=='all'&&o.ym.slice(5,7)!==m)return false;
   return true;
  }));
  while(sel.firstChild)sel.removeChild(sel.firstChild);
  list.forEach(function(o){
   var e=document.createElement('option');
   e.value=o.v;e.textContent=o.t;
   if(o.ym)e.dataset.ym=o.ym;
   sel.appendChild(e);
  });
  var still=list.some(function(o){return o.v===keep});
  sel.value=still?keep:(list[0]?list[0].v:'all');
  if(hint){
   hint.textContent=still?'':'当前文件夹不在所选年月里，已切到「'+
     (list[0]?list[0].t:'全部文件夹')+'」';
   hint.classList.toggle('show',!!hint.textContent);
  }
 }
 // 默认: 当前有具体文件夹就对齐它所在的年月, 否则用当前年+当前月
 var cur=src.filter(function(o){return o.v===sel.value})[0];
 if(cur&&cur.ym){fy.value=cur.ym.slice(0,4);fm.value=cur.ym.slice(5,7)}
 else{
  fy.value=[].some.call(fy.options,function(o){return o.value===curY})?curY:'all';
  fm.value=curM;
 }
 render();
 var _yms=src.map(function(o){return o.ym}).filter(Boolean).sort().reverse();
 if(!_yms.some(function(y){return y.slice(0,4)===fy.value&&y.slice(5,7)===fm.value})&&_yms.length){
  fy.value=_yms[0].slice(0,4);fm.value=_yms[0].slice(5,7);render();
 }
 fy.onchange=fm.onchange=function(){
  var keep=sel.value;render();
  if(keep&&keep!=='all'&&keep!=='__root__'&&sel.value!==keep){
   location='/admin/normalize?folder='+encodeURIComponent(sel.value);
  }
 };
})();
</script>
</body></html>""")

def folder_options(cur: str) -> str:
    rows = ""
    for d in list_folders():
        sel = " selected" if cur == d else ""
        rows += (f'    <option value="{html.escape(d)}" data-ym="{folder_ym(d)}" data-dl-ym="{deadline_ym(d)}"{sel}>'
                 f'{html.escape(d)}</option>\n')
    return rows.rstrip("\n")

def ym_options():
    """(年份下拉, 月份下拉) 的 option 串, 默认选中当前年月"""
    yms = {d: folder_ym(d) for d in list_folders()}
    years = sorted({v[:4] for v in yms.values() if v}, reverse=True)
    _now = time.localtime()
    cur_y, cur_m = str(_now.tm_year), f"{_now.tm_mon:02d}"
    years_html = '<option value="all">全部</option>' + "".join(
        f'<option value="{y}"{" selected" if y == cur_y else ""}>{y}</option>'
        for y in years)
    months_html = '<option value="all">全部</option>' + "".join(
        f'<option value="{m:02d}"{" selected" if f"{m:02d}" == cur_m else ""}>{m}</option>'
        for m in range(1, 13))
    return years_html, months_html

LOGIN_FAIL_FILE = os.path.join(DATA_DIR, ".login_fail.json")
LOGIN_MAX_FAIL = 5        # 1 分钟内允许的失败次数
LOGIN_WINDOW = 60         # 计数窗口(秒)

def _fail_load() -> dict:
    try:
        d = json.load(open(LOGIN_FAIL_FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}

def _fail_save(d: dict):
    try:
        tmp = LOGIN_FAIL_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, LOGIN_FAIL_FILE)
    except OSError:
        pass

# 是否信任反代写入的 IP 头。默认关闭: 直连时信任 X-Real-IP 等于让客户端
# 随意伪造 IP 绕过登录限速。只有确定前置 nginx 会覆盖该头时才开启。
TRUST_PROXY_HEADERS = os.environ.get("TRUSTED_PROXY", "").strip().lower() in ("1", "true", "yes", "on")

def client_ip() -> str:
    """真实客户端 IP。只有显式开启 TRUSTED_PROXY 时才采信反代头:
    X-Real-IP 直接信任; X-Forwarded-For 取第一段。否则用 remote_addr。"""
    if TRUST_PROXY_HEADERS:
        ip = (request.headers.get("X-Real-IP") or "").strip()
        if not ip:
            ip = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if ip:
            return ip
    return request.remote_addr or "-"
LOGIN_TPL = """<!doctype html><html lang=zh><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>管理员登录</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;
justify-content:center;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif;
background:linear-gradient(135deg,#eaf1ff,#f6ecff 55%,#e9f9ff)}
.box{width:min(92vw,380px);padding:30px 26px;border-radius:22px;
background:rgba(255,255,255,.72);border:1px solid rgba(255,255,255,.9);
box-shadow:0 18px 60px rgba(60,90,160,.16);backdrop-filter:blur(18px)}
h1{font-size:21px;margin:0 0 6px;color:#243049} p{font-size:13px;color:#71809b;margin:0 0 20px}
input{width:100%;padding:11px 13px;border-radius:12px;border:1.5px solid rgba(120,140,180,.4);
font-size:15px;outline:none;background:rgba(255,255,255,.9)}
input:focus{border-color:#4f7cff;box-shadow:0 0 0 3px rgba(79,124,255,.14)}
button{margin-top:14px;width:100%;padding:12px;border:none;border-radius:12px;cursor:pointer;
font-weight:700;font-size:15px;color:#fff;background:linear-gradient(120deg,#4f7cff,#7d5cff)}
.msg{color:#c0392b;font-size:13px;min-height:18px;margin-top:8px}
</style><body><div class=box><h1>管理员登录</h1><p>输入管理密码后即可进入后台，30 天内免重复登录。</p>
<form method=post action=/admin/login>
<input type=hidden name=next value="__NEXT__">
<input type=password name=password placeholder="管理密码" autofocus required>
<button type=submit>登录</button></form><div class=msg id=msg></div></div>
<script>
var p=new URLSearchParams(location.search);
if(p.get('err'))document.getElementById('msg').textContent='密码错误或尝试次数过多';
</script></body></html>"""

def _safe_next(raw: str) -> str:
    v = (raw or "").strip()
    # 只允许站内路径, 防止开放重定向
    return v if v.startswith("/") and not v.startswith("//") else "/admin"

@app.after_request
def _no_store_admin(resp):
    # 管理端页面必须每次回源, 避免浏览器把旧文案/旧设置缓存下来
    if request.path.startswith("/admin") and "text/html" in (resp.mimetype or ""):
        resp.headers["Cache-Control"] = "no-store"
    return resp

@app.get("/admin/login")
def admin_login_page():
    if is_admin():
        return redirect("/admin")
    return Response(LOGIN_TPL.replace("__NEXT__", html.escape(_safe_next(request.args.get("next")), quote=True)),
                    mimetype="text/html")

@app.post("/admin/logout")
def admin_logout():
    resp = redirect("/admin/login")
    resp.delete_cookie("hw_admin")
    return resp

@app.post("/admin/login")
def admin_login():
    """同学端「管理员」按钮的登录入口: 账号固定 admin, 只校验密码(=管理令牌)。
    同一 IP 1 分钟内失败 5 次即暂时拒绝。计数落盘, 因为 gunicorn 有多个 worker,
    内存计数在 worker 之间不共享。"""
    ip = client_ip()
    now = time.time()
    fails = {k: [t for t in v if now - t < LOGIN_WINDOW]
             for k, v in _fail_load().items() if isinstance(v, list)}
    hist = fails.get(ip, [])
    if len(hist) >= LOGIN_MAX_FAIL:
        return Response(json.dumps({"ok": False, "msg": "尝试次数过多，请 1 分钟后再试"},
                                   ensure_ascii=False),
                        mimetype="application/json")
    pwd = (request.form.get("password") or "").strip()
    if pwd and pwd == ADMIN_TOKEN:
        fails.pop(ip, None)
        _fail_save(fails)
        nxt = _safe_next(request.form.get("next"))
        if request.form.get("next"):
            resp = redirect(nxt)
        else:
            resp = Response(json.dumps({"ok": True, "url": "/admin"}),
                            mimetype="application/json")
        resp.set_cookie("hw_admin", _admin_session(), max_age=30 * 86400,
                        httponly=True, samesite="Lax", secure=request.is_secure)
        return resp
    hist.append(now)
    fails[ip] = hist
    _fail_save(fails)
    if request.form.get("next"):
        return redirect("/admin/login?err=1")
    return Response(json.dumps({"ok": False, "msg": "密码错误"}, ensure_ascii=False),
                    mimetype="application/json")

@app.get("/admin")
def admin():
    if not is_admin():
        abort(401)
    folder = norm_folder(request.args.get("folder"))
    # 管理页筛选中已去掉「全部文件夹/未分类」: 落到具体文件夹, 默认最近有变动的那个
    if folder in ("all", "__root__"):
        folder = default_folder()
    files = []
    for rel, fn, p, mt, sz in iter_all_files():
        if not match_folder(rel, folder):
            continue
        files.append((rel, fn, p, mt, sz))
    rows = ""
    for rel, fn, p, mt, sz in files:
        rel_path = (rel + "/" + fn) if rel else fn
        href_dl = "/admin/download/" + quote(rel_path)
        tag = (f'<span class=ftag>{html.escape(rel)}</span>' if rel
               else '<span class=ftag>未分类</span>')
        rows += (f"<div class=row data-fn=\"{html.escape(fn.lower())}\">"
                 f"<div class=fmeta><div class=fname>{html.escape(fn)}{tag}</div>"
                 f"<div class=fsub>{fmt_sz(sz)} · 上传于 {time.strftime('%Y-%m-%d %H:%M', time.localtime(mt))}</div></div>"
                 f"<div class=facts>"
                 f"<a class=btn href='{href_dl}'><svg class='svgico' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'><path d='M12 4.5v11'/><path d='m7.5 10.5 4.5 4.5 4.5-4.5'/><path d='M4.5 16v3a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3'/></svg>下载</a>"
                 f"<form method=post action=/admin/delete class=fdelform onsubmit=\"return confirm('确定删除该文件?')\">"
                 f'<input type=hidden name=token value="">'
                 f"<input type=hidden name=rel value=\"{html.escape(rel_path)}\">"
                 f"<input type=hidden name=folder value=\"{html.escape(folder)}\">"
                 f"<button type=submit class=\"btn danger\">删除</button></form>"
                 f"</div></div>")
    if not files:
        if folder != "all":
            fdesc = {"__root__": "未分类"}.get(folder, folder)
            rows = ('<div class=empty>当前文件夹下暂无文件<br>'
                    '<small style="color:#a5b0c2">筛选条件：文件夹 = ' + html.escape(fdesc)
                    + '<br>文件并未丢失，在「文件夹」下拉里选「全部文件夹」即可查看所有文件</small></div>')
        else:
            rows = "<div class=empty>这里空空如也，还没有任何文件</div>"
    fp = {"all": ("", ""), "__root__": ("未分类", "pill folder")}.get(
        folder, (folder, "pill folder"))
    folder_pill = (f'<span class="pill {fp[1]}">{html.escape(fp[0])}</span>'
                   if fp[0] else "")
    sel_all = " selected" if folder == "all" else ""
    sel_root = " selected" if folder == "__root__" else ""
    # 批量下载"无文件"等提示: 回到本页后以 alert 弹窗呈现, 不跳独立页面
    warn = (request.args.get("warn") or "").strip()[:300]
    warn_js = ("<script>alert(" + json.dumps(warn) + ");"
               "history.replaceState(null,'',location.pathname);</script>") if warn else ""
    roster = load_roster()
    roster_pairs = load_roster_pairs()
    id_cnt = sum(1 for _, s in roster_pairs if s)
    roster_status = (f"共 {len(roster)} 人（{id_cnt} 人有学号）" if roster
                     else "未设置（点「编辑名单」导入）")
    ann = load_announcement()
    ann_text = ann["text"] if ann else ""
    ann_status = (f"已发布（{ann['time']}，同学端可见）" if ann else "暂无公告")
    _cfg = load_config()
    _rec = _cfg.get("recognize", True)
    _norm = _cfg.get("normalize", True) and _rec
    norm_btn = (f'   <a class="btn" href="/admin/normalize'
                f'?folder={quote(folder)}"><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5a9 9 0 0 1 1.8 4.7A9 9 0 0 1 18.5 10a9 9 0 0 1-4.7 1.8A9 9 0 0 1 12 16.5a9 9 0 0 1-1.8-4.7A9 9 0 0 1 5.5 10a9 9 0 0 1 4.7-1.8A9 9 0 0 1 12 3.5Z"/><path d="M18.5 16.5c.3.9.9 1.5 1.8 1.8-.9.3-1.5.9-1.8 1.8-.3-.9-.9-1.5-1.8-1.8.9-.3 1.5-.9 1.8-1.8Z"/></svg>规范文件名</a>' if _norm else '')
    _chk_svg = ('<svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
                '<rect x="6" y="4.5" width="12" height="16" rx="2.2"/>'
                '<path d="M9.5 3.2h5a1.2 1.2 0 0 1 1.2 1.2V6H8.3V4.4a1.2 1.2 0 0 1 1.2-1.2Z"/>'
                '<path d="m9 13 2 2 4-4.5"/></svg>')
    check_icon = (f'<button type=button class=ticbtn id=btnCheck title="作业核对" '
                  f'onclick="location=\'/admin/check'
                  f'?folder={quote(folder)}\'">{_chk_svg}</button>'
                  if _rec else '')
    if not _rec:
        check_hint = ('名单识别已在「设置」里关闭——开启后右上角出现核对入口，'
                      '同学上传时也才有重复提交提示。')
    elif not _norm:
        check_hint = ('按当前筛选的文件夹核对谁没交；自动规范化已关闭（上传的文件保持原名，'
                      '同名加 (1)），所以在「设置」里开启后才有「规范文件名」批量入口。')
    else:
        check_hint = ('点右上角的核对图标查看当前文件夹的核对报告（谁没交/已交明细）；'
                      '同学上传后若识别出是谁（且名单有其学号），文件会按命名模板自动改名，'
                      '「规范文件名」可批量处理历史文件')
    # 文件夹专属命名模板列表
    _ftpls = load_folder_tpls()
    _rows = ""
    for _f in list_folders():
        if _f in _ftpls and not folder_rule_inactive(_f):
            _rows += (f'<div class=ftplrow>'
                      f'<span class=ftag>{html.escape(_f)}</span>'
                      f'<span class=ftpltpl>{html.escape(_ftpls[_f])}</span>'
                      f'<form method=post action=/admin/folder_tpl class=ftplxform '
                      f'onsubmit="return confirm(\'取消该文件夹的单独命名规则，恢复全局模板？\')">'
                      f'<input type=hidden name=token value="">'
                      f'<input type=hidden name=folder value="{html.escape(folder)}">'
                      f'<input type=hidden name=tpl_folder value="{html.escape(_f)}">'
                      f'<input type=hidden name=tpl_value value="">'
                      f'<button type=submit class=ftplx title="取消该文件夹的单独规则，恢复全局模板">取消</button>'
                      f'</form></div>')
    ftpl_rows = _rows or ('<div style="font-size:13px;color:#8a97ab">'
                          '暂无单独设置的文件夹，全部使用全局模板</div>')
    # 文件夹提交截止时间: 选中文件夹后直接编辑
    _dls = load_folder_deadlines()
    _dlfopts = ""
    for _f in list_folders():
        _dt = _dls.get(_f, "")
        _dlfopts += (f'<option value="{html.escape(_f)}" data-ym="{folder_ym(_f)}" '
                     f'data-dl-ym="{deadline_ym(_f)}" '
                     f'data-dt="{html.escape(_dt)}">{html.escape(_f)}</option>')
    # 已设置的截止时间列表: 只列还没到期的; 已过期 = 失效, 不再展示(上传也已被拦)
    _dlrows = ""
    for _f in list_folders():
        _dt = _dls.get(_f, "")
        if not _dt or folder_rule_inactive(_f):
            continue
        _dlrows += (f'<div class=ftplrow data-ym="{folder_ym(_f)}" data-dl-ym="{deadline_ym(_f)}">'
                    f'<span class=ftag>{html.escape(_f)}</span>'
                    f'<span class=ftpltpl>截止 {html.escape(deadline_text(_dt))}</span>'
                    f'<form method=post action=/admin/folder_deadline class=ftplxform '
                    f'onsubmit="return confirm(\'取消该文件夹的截止时间？\')">'
                    f'<input type=hidden name=token value="">'
                    f'<input type=hidden name=folder value="{html.escape(folder)}">'
                    f'<input type=hidden name=dl_folder value="{html.escape(_f)}">'
                    f'<input type=hidden name=action value=clear>'
                    f'<button type=submit class=ftplx title="取消该文件夹的截止时间">取消</button>'
                    f'</form></div>')
    _dly, _dlm = ym_options()
    deadline_err = ('<p class=note style="display:block;color:#c0392b">'
                    '日期或时间无效：请选择有效的日期和时间。</p>'
                    if request.args.get("dlerr") == "1" else "")
    # 文件格式限制
    _exts = load_folder_exts()
    _extfopts = ""
    for _f in list_folders():
        _ex = ",".join(_exts.get(_f, []))
        _extfopts += (f'<option value="{html.escape(_f)}" data-ym="{folder_ym(_f)}" '
                      f'data-dl-ym="{deadline_ym(_f)}" '
                      f'data-ext="{html.escape(_ex)}">{html.escape(_f)}</option>')
    # 已设置的格式限制列表(按年月过滤, 由前端 JS 控制显示)
    _extrows = ""
    for _f in list_folders():
        _ex = _exts.get(_f, [])
        if not _ex or folder_rule_inactive(_f):
            continue
        _extrows += (f'<div class=ftplrow data-ym="{folder_ym(_f)}" data-dl-ym="{deadline_ym(_f)}">'
                     f'<span class=ftag>{html.escape(_f)}</span>'
                     f'<span class=ftpltpl>允许 {html.escape(", ".join(_ex))}</span>'
                     f'<form method=post action=/admin/folder_ext class=ftplxform '
                     f'onsubmit="return confirm(\'清除该文件夹的格式限制（恢复为不限制）？\')">'
                     f'<input type=hidden name=token value="">'
                     f'<input type=hidden name=folder value="{html.escape(folder)}">'
                     f'<input type=hidden name=ext_folder value="{html.escape(_f)}">'
                     f'<input type=hidden name=action value=clear>'
                     f'<button type=submit class=ftplx title="清除该文件夹的格式限制">取消</button>'
                     f'</form></div>')
    _ey, _em = ym_options()
    ext_err = ('<p class=note style="display:block;color:#c0392b">'
               '格式不合法：每个格式都必须以 . 开头，多个用逗号分隔，且不能包含危险扩展名。</p>'
               if request.args.get("exterr") == "1" else "")
    ext_msg = ""
    if request.args.get("extok") == "1":
        ext_msg = ('<p class=note style="display:block;color:#2e7d5b">'
                   '格式限制已保存；没有发现不符合格式的旧文件。</p>')
    elif request.args.get("extclear") == "1":
        ext_msg = ('<p class=note style="display:block;color:#2e7d5b">'
                   '已取消该文件夹的格式限制。</p>')
    elif request.args.get("extkeep") == "1":
        ext_msg = ('<p class=note style="display:block;color:#8a5a00">'
                   '已保留不符合格式的旧文件；以后新上传按新格式限制。</p>')
    elif request.args.get("extdel") is not None:
        try:
            _del_n = int(request.args.get("extdel") or "0")
        except ValueError:
            _del_n = 0
        ext_msg = (f'<p class=note style="display:block;color:#2e7d5b">'
                   f'已删除 {_del_n} 个不符合格式的旧文件。</p>')
    ext_warn = ""
    if folder not in ("", "all", "__root__"):
        _bad = illegal_files(folder) if _exts.get(folder) else []
        if _bad:
            ext_warn = (f'<p class=note style="display:block;color:#8a5a00">'
                        f'当前文件夹有 <b>{len(_bad)}</b> 个旧文件不符合格式，'
                        f'<a href="/admin/folder_ext/review'
                        f'?folder={quote(folder)}">点此处理</a>。</p>')
    _my, _mm = ym_options()
    up_css, up_body, up_js = upload_pane_parts()
    page = (ADMIN_TPL
            .replace("__N__", str(len(files)))
            .replace("__MYEARS__", _my)
            .replace("__MMONTHS__", _mm)
            .replace("__CLS__", html.escape(load_default_class()))
            .replace("__FTPL_ROWS__", ftpl_rows)
            .replace("__DEADLINE_FOLDER_OPTS__", _dlfopts)
            .replace("__DEADLINE_YEARS__", _dly)
            .replace("__DEADLINE_MONTHS__", _dlm)
            .replace("__DEADLINE_ROWS__", _dlrows)
            .replace("__EXT_ROWS__", _extrows)
            .replace("__DEADLINE_ERR__", deadline_err)
            .replace("__EXT_FOLDER_OPTS__", _extfopts)
            .replace("__EXT_YEARS__", _ey)
            .replace("__EXT_MONTHS__", _em)
            .replace("__EXT_ERR__", ext_err)
            .replace("__EXT_MSG__", ext_msg)
            .replace("__EXT_WARN__", ext_warn)
            .replace("__FTPL_OPTS__", folder_options(""))
            .replace("__ROSTER_STATUS__", roster_status)
            .replace("__RECON__", " checked" if _cfg.get("recognize") else "")
            .replace("__NORMON__", " checked" if _cfg.get("normalize") else "")
            .replace("__NORM_BTN__", norm_btn)
            .replace("__CHECK_ICON__", check_icon)
            .replace("__CHECK_HINT__", check_hint)
            .replace("__UP_CSS__", up_css)
            .replace("__UP_BODY__", up_body)
            .replace("__UP_JS__", up_js)
            .replace("__TPL__", html.escape(load_config()["template"]))
            .replace("__MAX_MB_CFG__", str(load_config()["max_mb"]))
            .replace("__ANNOUNCE_TEXT__", html.escape(ann_text))
            .replace("__ANNOUNCE_STATUS__", ann_status)
            .replace("__WARN__", warn_js)
            .replace("__FOLDER_PILL__", folder_pill)
            .replace("__CURFOLDER__", folder)
            .replace("__SEL_ALL__", sel_all)
            .replace("__SEL_ROOT__", sel_root)
            .replace("__SEL_DL_ALL__", sel_all)
            .replace("__SEL_DL_ROOT__", sel_root)
            .replace("__FOLDER_OPTS__", folder_options(folder))
            .replace("__DL_FOLDER_OPTS__", folder_options(folder))
            .replace("__ROWS__", rows))
    return no_store(Response(page, mimetype="text/html"))

def _back_query():
    """构造带回筛选状态的跳转参数"""
    folder = norm_folder(request.args.get("folder"))
    return f"folder={quote(folder)}"

@app.post("/admin/announcement")
def admin_announcement():
    """发布/更新/撤下公告; 发布后立即显示在同学上传页顶部"""
    if not is_admin():
        abort(401)
    if (request.form.get("action") or "publish") == "clear":
        save_announcement("")   # 空内容 = 撤下
    else:
        save_announcement(request.form.get("text") or "")
    folder = norm_folder(request.form.get("folder"))
    return redirect(f"/admin?folder={quote(folder)}")

@app.post("/admin/settings")
def admin_settings():
    """保存上传设置: 自动规范化开关 + 命名模板 + 客户端上限"""
    if not is_admin():
        abort(401)
    cfg = load_config()
    cfg["recognize"] = (request.form.get("recognize") == "1")
    cfg["normalize"] = (request.form.get("normalize") == "1") and cfg["recognize"]
    tpl = (request.form.get("template") or "").strip()[:120]
    if template_valid(tpl):
        cfg["template"] = tpl
    cfg["max_mb"] = _clamp(request.form.get("max_mb"), 10, 2048, cfg["max_mb"])
    save_config(cfg)
    save_default_class(request.form.get("class_name") or "")
    folder = norm_folder(request.form.get("folder"))
    return redirect(f"/admin?folder={quote(folder)}")

@app.post("/admin/folder_tpl")
def admin_folder_tpl():
    """保存/清除某个文件夹的专属命名模板(留空 = 清除, 回落到全局模板)"""
    if not is_admin():
        abort(401)
    target = safe_name((request.form.get("tpl_folder") or "").strip()[:64])
    tpl = (request.form.get("tpl_value") or "").strip()[:120]
    d = load_folder_tpls()
    if target in list_folders():
        if tpl and template_valid(tpl):
            d[target] = tpl
        elif not tpl:
            d.pop(target, None)
    save_folder_tpls(d)
    folder = norm_folder(request.form.get("folder"))
    return redirect(f"/admin?folder={quote(folder)}")

@app.post("/admin/folder_deadline")
def admin_folder_deadline():
    """保存/删除单个文件夹的提交截止时间"""
    if not is_admin():
        abort(401)
    target = safe_name((request.form.get("dl_folder") or "").strip()[:64])
    action = (request.form.get("action") or "save").strip()
    d = load_folder_deadlines()
    err = False
    if target in list_folders():
        if action == "clear":
            d.pop(target, None)
        else:
            ddate = (request.form.get("dl_date") or "").strip()
            dtime = (request.form.get("dl_time") or "").strip() or "23:59"
            dt = resolve_deadline(target, f"{ddate} {dtime}") if ddate else None
            if dt:
                d[target] = dt.strftime("%Y-%m-%d %H:%M")
            else:
                err = True
    else:
        err = True
    save_folder_deadlines(d)
    folder = norm_folder(request.form.get("folder"))
    q = f"/admin?folder={quote(folder)}"
    if err:
        q += "&dlerr=1"
    return redirect(q)

@app.post("/admin/folder_ext")
def admin_folder_ext():
    """保存/删除单个文件夹的允许扩展名"""
    if not is_admin():
        abort(401)
    target = safe_name((request.form.get("ext_folder") or "").strip()[:64])
    action = (request.form.get("action") or "save").strip()
    d = load_folder_exts()
    err = False
    if target in list_folders():
        if action == "clear":
            d.pop(target, None)
        else:
            exts, msg = normalize_exts(request.form.get("ext_value") or "")
            if msg:
                err = True
            elif exts:
                d[target] = exts
            else:
                d.pop(target, None)
    else:
        err = True
    save_folder_exts(d)
    folder = norm_folder(request.form.get("folder"))
    q = f"/admin?folder={quote(folder)}"
    if err:
        q += "&exterr=1"
        return redirect(q)
    if target in list_folders() and action == "save" and illegal_files(target):
        return redirect(f"/admin/folder_ext/review?folder={quote(target)}")
    if target in list_folders() and d.get(target):
        q += "&extok=1"
    else:
        q += "&extclear=1"
    return redirect(q)

@app.get("/admin/folder_ext/review")
def admin_folder_ext_review():
    """管理员设置格式限制后, 提示文件夹内已有的不合法扩展名文件"""
    if not is_admin():
        abort(401)
    folder = safe_name((request.args.get("folder") or "").strip()[:64])
    if folder not in list_folders():
        abort(404)
    exts = load_folder_exts().get(folder, [])
    bad = illegal_files(folder)
    if not exts or not bad:
        return redirect(f"/admin?folder={quote(folder)}&extkeep=1")
    rows = "".join(
        f'<div class=ilrow><span class=ilname>{html.escape(fn)}</span>'
        f'<span class=ilsz>{fmt_sz(sz)}</span></div>' for fn, sz in bad)
    page = f"""<!doctype html><html lang=zh><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>格式限制确认</title><style>{GLASS_CSS}
body{{padding:26px 18px}}
.wrap{{max-width:760px;margin:0 auto}}
h1{{font-size:26px;margin-bottom:10px}}
.sub{{color:#5a6a81;line-height:1.8;margin-bottom:16px}}
.panel{{padding:18px 20px}}
.illist{{border:1px solid rgba(120,140,180,.22);border-radius:12px;max-height:340px;overflow:auto;margin:10px 0 14px}}
.ilrow{{display:flex;justify-content:space-between;gap:12px;padding:9px 12px;
 border-bottom:1px solid rgba(120,140,180,.14);font-size:13px;color:#31405e}}
.ilrow:last-child{{border-bottom:0}}
.ilname{{word-break:break-all}}
.ilsz{{color:#8a97ab;white-space:nowrap}}
.warn{{font-size:13px;color:#8a5a00;background:rgba(255,193,79,.14);
 border:1px solid rgba(224,150,40,.28);border-radius:10px;padding:10px 12px;line-height:1.8}}
.acts{{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px;align-items:center}}
.acts .cta,.acts .btn{{justify-content:center;text-align:center}}
</style>
<div class=wrap>
<h1>格式限制已保存</h1>
<p class=sub>文件夹「<b>{html.escape(folder)}</b>」现在只允许 <b>{html.escape(','.join(exts))}</b>，但里面还有 <b>{len(bad)}</b> 个扩展名不符合的旧文件。</p>
<div class="glass panel">
 <div class=illist>{rows}</div>
 <p class=warn>请选择处理方式：<b>删除</b>会立即删除下列文件，不可恢复；<b>保留</b>则旧文件继续存在，但以后新上传只能使用允许的格式。</p>
 <div class=acts>
  <form method=post action=/admin/folder_ext/delete_illegal
        onsubmit="return confirm('确定删除这 {len(bad)} 个文件？不可恢复')">
   <input type=hidden name=token value="">
   <input type=hidden name=folder value="{html.escape(folder)}">
   <button type=submit class="btn danger">删除这些文件</button>
  </form>
  <a class=cta href="/admin?folder={quote(folder)}&extkeep=1">保留这些文件</a>
 </div>
</div>
</div></html>"""
    return no_store(Response(page, mimetype="text/html"))

@app.post("/admin/folder_ext/delete_illegal")
def admin_folder_ext_delete_illegal():
    """删除当前文件夹内扩展名不符合限制的旧文件"""
    if not is_admin():
        abort(401)
    folder = safe_name((request.form.get("folder") or "").strip()[:64])
    if folder not in list_folders():
        abort(404)
    n = 0
    for fn, _sz in illegal_files(folder):
        try:
            os.remove(os.path.join(UPLOAD_DIR, folder, fn))
            n += 1
        except OSError:
            pass
    return redirect(f"/admin?folder={quote(folder)}&extdel={n}")

@app.post("/admin/folder/add")
def folder_add():
    if not is_admin():
        abort(401)
    name = safe_name((request.form.get("name") or "").strip())[:32]
    if name and name not in list_folders():
        os.makedirs(os.path.join(UPLOAD_DIR, name), exist_ok=True)
        set_folder_meta(name)          # 记录创建年月, 之后按它归入年/月筛选
    return redirect(f"/admin?{_back_query()}")

@app.post("/admin/folder/delete")
def folder_delete():
    """删整个文件夹(连同里面的文件)。只接受 POST, 防 GET 预取误删。"""
    if not is_admin():
        abort(401)
    name = safe_name((request.form.get("name") or "").strip())[:32]
    if name and name in list_folders():
        # 删除文件夹时, 其中所有文件一并删除
        shutil.rmtree(os.path.join(UPLOAD_DIR, name), ignore_errors=True)
        drop_folder_meta(name)
        drop_folder_rules(name)
    return redirect(f"/admin?{_back_query()}")

@app.post("/admin/folder/rename")
def folder_rename():
    """重命名文件夹: 只改目录名, 里面的原封不动"""
    if not is_admin():
        abort(401)
    old = safe_name((request.form.get("name") or "").strip())[:32]
    new = safe_name((request.form.get("new") or "").strip())[:32]
    if old and new and old != new and old in list_folders() \
       and new not in list_folders():
        os.rename(os.path.join(UPLOAD_DIR, old), os.path.join(UPLOAD_DIR, new))
        rename_folder_meta(old, new)   # 创建年月记录跟着走
        move_folder_rules(old, new)
        # 重命名成功后, 筛选自动切到新名字
        return redirect(f"/admin?folder={quote(new)}")
    msg = "重命名失败：新名称不合法或已存在同名文件夹"
    return redirect(f"/admin?folder={quote(old)}"
                    f"&warn={quote(msg)}")

@app.get("/admin/roster")
def admin_roster():
    """应交名单编辑页"""
    if not is_admin():
        abort(401)
    folder = norm_folder(request.args.get("folder"))
    pairs = load_roster_pairs()
    try:
        triples = parse_roster_full(open(ROSTER_FILE, encoding="utf-8").read())
    except OSError:
        triples = [(n, s, "") for n, s in pairs]
    text = "\n".join((f"{n}\t{s}\t{c}" if c else (f"{n}\t{s}" if s else n))
                     for n, s, c in triples)
    page = (ROSTER_TPL
            .replace("__CNT__", str(len(pairs)))
            .replace("__IDCNT__", str(sum(1 for _, s in pairs if s)))
            .replace("__NAMES__", html.escape(text))
            .replace("__FOLDER__", folder)
            .replace("__BACK__", f"folder={quote(folder)}"))
    return no_store(Response(page, mimetype="text/html"))

@app.post("/admin/roster")
def admin_roster_save():
    """保存应交名单(姓名+学号; 换行/逗号/分号分隔均可, 自动去重)"""
    if not is_admin():
        abort(401)
    triples = parse_roster_full(request.form.get("names") or "")
    with open(ROSTER_FILE, "w") as f:
        f.write("\n".join((f"{n}\t{s}\t{c}" if c else (f"{n}\t{s}" if s else n))
                          for n, s, c in triples))
    folder = norm_folder(request.form.get("folder"))
    return redirect(f"/admin?folder={quote(folder)}")

@app.get("/admin/check")
def admin_check():
    """作业核对: 按当前文件夹比对名单, 输出已交/未交/无法识别"""
    if not is_admin():
        abort(401)
    # 核对必须针对明确的单个文件夹: 不允许「全部文件夹 / 未分类」,
    # 否则同一同学的多份作业会被算成重复提交。
    folders = list_folders()
    if not folders:
        return no_store(Response(
            "<!doctype html><meta charset=utf-8><script>alert("
            + json.dumps("还没有任何文件夹，无法核对。请先在管理页新建文件夹并上传作业。")
            + ");location='/admin';</script>",
            mimetype="text/html"))
    folder = request.args.get("folder") or ""
    if folder not in folders:
        # 默认落到「文件最多」的文件夹(通常就是当前这次作业), 避免落到空文件夹
        def _fcnt(d):
            try:
                dd = os.path.join(UPLOAD_DIR, d)
                return sum(1 for x in os.listdir(dd)
                           if os.path.isfile(os.path.join(dd, x)))
            except OSError:
                return 0
        folder = max(folders, key=lambda d: (_fcnt(d), d))
    roster = load_roster()
    if not roster:
        return no_store(Response(
            "<!doctype html><meta charset=utf-8><script>alert("
            + json.dumps("还没有设置应交名单。请先回到管理页点「编辑名单」导入全班姓名。")
            + ");location='/admin';</script>",
            mimetype="text/html"))
    files = []
    for rel, fn, p, mt, sz in iter_all_files():
        if not match_folder(rel, folder):
            continue
        files.append((rel, fn, p, mt, sz))
    submitted, matched, unknown = match_roster(roster, files, load_roster_pairs())
    # 免交名单: 只对当前文件夹生效, 从「应交」和「未交」里扣除
    exempt = exempt_of(folder, roster)
    exset = set(exempt)
    effective = [x for x in roster if x not in exset]
    n = len(effective)                      # 应交人数 = 名单 - 免交
    ok = sum(1 for x in effective if x in submitted)
    unk = len(unknown)
    missing = [x for x in effective if x not in submitted]
    miss = len(missing)
    pct = round(ok / n * 100) if n else 0
    if missing:
        missbox = ('<div class=miss>' + "".join(
            f'<span class=mtag>{html.escape(x)}</span>' for x in missing) + '</div>')
    elif n == 0:
        missbox = '<div class="allok b">当前文件夹已全部设为免交，无需核对</div>'
    else:
        missbox = '<div class="allok g">全部交齐，无一遗漏！</div>'
    okrows = ""
    for name in effective:
        if name in submitted:
            fl = submitted[name]
            cls = "okrow multi" if len(fl) > 1 else "okrow"
            fl_html = "<br>".join(f"{html.escape(x)}" for x in fl)
            okrows += (f'<div class="{cls}"><span class=nm>{html.escape(name)}'
                       f'<span class=cnt>{len(fl)} 个文件</span></span>'
                       f'<span class=fl>{fl_html}</span></div>')
    # 免交了但确实提交了的人: 不计入统计, 只在已交明细里标注
    ex_sub = [x for x in exempt if x in submitted]
    for name in ex_sub:
        fl_html = "<br>".join(html.escape(x) for x in submitted[name])
        okrows += (f'<div class="okrow exempted"><span class=nm>{html.escape(name)}'
                   f'<span class="cnt exbadge">免交·已提交</span></span>'
                   f'<span class=fl>{fl_html}</span></div>')
    exnote = (f'<p class=foot>另有 {len(ex_sub)} 位已设为免交，但他们确实提交了，'
              '不计入统计，仅在此标注。</p>') if ex_sub else ""
    okbox = ((exnote + okrows) if okrows
             else '<div class="allok b">当前范围内还没有任何人交文件</div>')
    if unknown:
        unkbox = "".join(
            f'<div class=unkrow><span class=fn>{html.escape(fn)}</span>'
            f'<span class=ftag>{html.escape(rel) if rel else "未分类"}</span></div>'
            for rel, fn in unknown)
    else:
        unkbox = '<div class="allok g">所有文件都能对应到名单中的同学</div>'
    fdesc = folder
    scope = f"文件夹：{html.escape(fdesc)}"
    fopts = "".join(
        f'<option value="{html.escape(f)}" data-ym="{folder_ym(f)}" data-dl-ym="{deadline_ym(f)}"'
        f'{" selected" if f == folder else ""}>'
        f'{html.escape(f)}</option>' for f in folders)
    note = ('<br><span style="color:#b8860b;font-size:13px">⚠️ 当前文件夹下没有任何文件，因此所有人都计入未交</span>'
            if not files else "")
    # 免交名单 UI: 已选标签 + 可展开的全员勾选框(默认收起, 不挤压报告)
    exchips = ("".join(f'<span class=exchip>{html.escape(x)}</span>' for x in exempt)
               or '<span class=exnone>当前文件夹还没有免交的同学</span>')
    exchecks = "".join(
        f'<label class=exchk><input type=checkbox name=names '
        f'value="{html.escape(x)}"{" checked" if x in exset else ""}>'
        f'<span>{html.escape(x)}</span></label>' for x in roster)
    exstat = (f'<div><div class=num style="color:#b8860b">{len(exempt)}</div>'
              f'<div class=cap>免交（不计入应交）</div></div>' if exempt else "")
    _my, _mm = ym_options()
    page = (CHECK_TPL
            .replace("__MYEARS__", _my)
            .replace("__MMONTHS__", _mm)
            .replace("__SCOPE__", scope)
            .replace("__NOTE__", note)
            .replace("__FOLDER_OPTS__", fopts)
            .replace("__N__", str(n))
            .replace("__OK__", str(ok))
            .replace("__MISS__", str(miss))
            .replace("__PCT__", str(pct))
            .replace("__UNK__", str(unk))
            .replace("__MISSBOX__", missbox)
            .replace("__OKBOX__", okbox)
            .replace("__UNKBOX__", unkbox)
            .replace("__EXSTAT__", exstat)
            .replace("__EXCNT__", str(len(exempt)))
            .replace("__EXCHIPS__", exchips)
            .replace("__EXCHECKS__", exchecks)
            .replace("__CURFOLDER__", html.escape(folder))
            .replace("__BACK__", f"folder={quote(folder)}")
            .replace("__EXPORT_URL__", "/admin/export_xlsx?folder=" + quote(folder)))
    return no_store(Response(page, mimetype="text/html"))


def _clean_folder_title(folder: str) -> str:
    """去掉文件夹名前导的数字/小数点/空格等, 保留正文。
    例: "11.23 马原 第一次作业" -> "马原 第一次作业" """
    return re.sub(r'^[\d.\s]+', '', folder or '').strip()


@app.get("/admin/export_xlsx")
def admin_export_xlsx():
    """导出核对统计表 xlsx: 未交在前、已交在后, 均按名单顺序; 排除免交。"""
    if not is_admin():
        abort(401)
    folder = norm_folder(request.args.get("folder"))
    if folder in ("all", "__root__") or folder not in list_folders():
        abort(400, "请指定具体文件夹")
    roster = load_roster()
    pairs = load_roster_pairs()
    files = [(rel, fn, p, mt, sz) for rel, fn, p, mt, sz in iter_all_files()
             if match_folder(rel, folder)]
    submitted, _matched, _unknown = match_roster(roster, files, pairs)
    exset = set(exempt_of(folder, roster))
    effective = [n for n in roster if n not in exset]
    miss = [n for n in effective if n not in submitted]
    ok = [n for n in effective if n in submitted]
    sid = dict(pairs)
    clean = _clean_folder_title(folder)
    cls = load_default_class()
    title = f"{cls} {clean} 收集情况"
    rows = [([title], "title"),
            (["学号", "姓名", "提交情况"], "header")]
    # 两组各自按学号升序(学号为空的排最后)
    def by_sid(n):
        v = sid.get(n, "")
        return (v == "", v)
    # 未缴交分组小标题 + 名单(按学号升序)
    rows.append(([f"未缴交（{len(miss)}人）"], "group_miss"))
    for name in sorted(miss, key=by_sid):
        rows.append(([sid.get(name, ""), name, "未缴交"], "data"))
    # 已缴交分组小标题 + 名单(按学号升序)
    rows.append(([f"已缴交（{len(ok)}人）"], "group_ok"))
    for name in sorted(ok, key=by_sid):
        rows.append(([sid.get(name, ""), name, "已缴交"], "data"))
    data = build_xlsx(rows)
    dlname = f"{clean}收集情况.xlsx"
    # 中文文件名用 RFC5987 编码, 保证浏览器正确保存
    from urllib.parse import quote as _q
    resp = Response(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp.headers["Content-Disposition"] = ("attachment; filename*=UTF-8''" + _q(dlname))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp

@app.post("/admin/exempt")
def admin_exempt():
    """保存某个文件夹的免交名单(整体覆盖)。
    只对该文件夹的核对口径生效(逾期应交/未交自动扣除), 长期落盘保存。"""
    if not is_admin():
        abort(401)
    folder = (request.form.get("folder") or "").strip()
    if folder not in list_folders():
        abort(400, "文件夹不存在")
    roster = load_roster()
    order = {n: i for i, n in enumerate(roster)}
    picked = [n.strip() for n in request.form.getlist("names")]
    picked = sorted({n for n in picked if n in roster}, key=lambda n: order.get(n, 9999))
    data = load_exempt()
    if picked:
        data[folder] = picked
    else:
        data.pop(folder, None)      # 全不勾 = 清空该文件夹的免交设置
    save_exempt(data)
    return redirect(f"/admin/check?folder={quote(folder)}")

def folder_files(folder: str):
    """收集某文件夹(或全部)下的所有文件 [(rel, fn, path)]; all 时含各子目录"""
    return [(rel, fn, p) for rel, fn, p, mt, sz in iter_all_files()
            if match_folder(rel, folder)]

@app.get("/admin/zipcheck")
def admin_zipcheck():
    """轻量预检: 前端点打包下载先 fetch 它, 无文件时就地 alert, 不发生任何跳转"""
    if not is_admin():
        abort(401)
    folder = norm_folder(request.args.get("folder"))
    fs = folder_files(folder)
    fdesc = {"all": "全部文件夹", "__root__": "未分类"}.get(folder, folder)
    msg = "" if fs else f"文件夹「{fdesc}」下没有任何文件，未执行下载。"
    return Response(json.dumps({"total": len(fs), "msg": msg}),
                    mimetype="application/json")

@app.get("/admin/range")
def admin_range():
    """按文件夹打包下载 ZIP; 选「全部文件夹」时保留目录结构防重名冲突"""
    if not is_admin():
        abort(401)
    folder = norm_folder(request.args.get("folder"))
    fs = folder_files(folder)
    fdesc = {"all": "全部文件夹", "__root__": "未分类"}.get(folder, folder)
    if not fs:
        # 兜底: 正常流程前端已用 zipcheck 就地弹窗, 不会走到这里
        msg = f"文件夹「{fdesc}」下没有任何文件，未执行下载。"
        return redirect(f"/admin?folder={quote(folder)}"
                        f"&warn={quote(msg)}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, fn, p in fs:
            arc = (rel + "/" + fn) if rel else fn
            z.write(p, arcname=arc)
    buf.seek(0)
    fname = "作业_全部文件夹.zip" if folder == "all" else f"作业_{fdesc}.zip"
    return send_file(buf, as_attachment=True,
                     download_name=fname, mimetype="application/zip")

REASON_TXT = {
    "canonical": "已是当前模板格式",
    "unknown": "没识别出是谁",
    "ambiguous": "命中多个姓名（如小组作业），不猜",
    "noid": "名单缺学号",
    "off": "自动规范化已关闭",
}

@app.get("/admin/normalize")
def admin_normalize():
    """文件名规范化预览: 列出「原名→标准名」对照, 不直接改, 需确认后执行"""
    if not is_admin():
        abort(401)
    folder = norm_folder(request.args.get("folder"))
    pairs = load_roster_pairs()
    fdesc = {"all": "全部文件夹", "__root__": "未分类"}.get(folder, folder)
    scope = f"范围：文件夹「{html.escape(fdesc)}」"
    has_ids = any(sid for _, sid in pairs)
    cfg_pre = load_config()
    enabled = cfg_pre.get("normalize") and cfg_pre.get("recognize")
    ren, skip = [], []
    if enabled and has_ids:
        for rel, fn, p in folder_files(folder):
            new, why = normalize_plan(fn, pairs, p)
            (ren if new else skip).append((fn, new or REASON_TXT.get(why, why), rel))
    renbox = ""
    for fn, new, rel in ren:
        tag = f'<span class=ftag>{html.escape(rel)}</span>' if rel else ""
        renbox += (f'<div class=nrow><span class=old>{html.escape(fn)}</span>'
                   f'<span class=arrow>➜</span>'
                   f'<span class=new>{html.escape(new)}</span>{tag}</div>')
    if not renbox:
        renbox = '<div class=allok>没有需要重命名的文件</div>'
    if skip:
        skipsec = ('<section class="glass panel"><h3><svg class=svgico viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="7" y="5" width="3.5" height="14" rx="1"/><rect x="13.5" y="5" width="3.5" height="14" rx="1"/></svg>保持不变（'
                   + str(len(skip)) + ' 个）</h3>'
                   + "".join(f'<div class=srow>{html.escape(fn)}'
                             f'<span class=rsn>{html.escape(why)}</span></div>'
                             for fn, why, rel in skip) + '</section>')
    else:
        skipsec = ""
    if not enabled:
        note = ('<br><span style="color:#b8860b">自动规范化已在管理页关闭</span>')
        warnbox = ('<div class=warnbox><b>「名单识别与自动规范化」当前是关闭状态。</b>'
                   '点管理页右上角的设置按钮打开开关即可——打开后上传的文件会按命名模板'
                   '自动改名，这里也能批量处理历史文件。'
                   '（关闭不影响「作业核对」功能。）</div>')
        gobtn = ""
    elif not has_ids:
        note = ('<br><span style="color:#b8860b">名单里还没有学号，自动重命名未启用</span>')
        warnbox = ('<div class=warnbox><b>名单里还没有学号。</b>自动重命名需要「姓名 + 学号」配对——'
                   '请先回管理页点「编辑名单」，把带学号的全员名单重新粘贴保存一次。'
                   '（只用姓名不带学号，核对功能不受影响，但文件不会自动改名。）</div>')
        gobtn = ""
    else:
        note = ""
        warnbox = ('<div class=warnbox><b>此操作会真正重命名文件，不可撤销。</b>'
                   '请核对上面的清单——文件名按该文件夹的命名规则生成'
                   '（「设置」里的文件夹专属模板优先，没有则用全局模板）；'
                   '认不出是谁的、命中多个姓名的（如小组作业）会保持原样，列在下方「保持不变」里。</div>')
        gobtn = (f'<form method=post action=/admin/normalize/run class=goform '
                 f'onsubmit="return confirm(\'确认执行这 {len(ren)} 个重命名？\')">'
                 f'<input type=hidden name=token value="">'
                 f'<input type=hidden name=folder value="{html.escape(folder)}">'
                 f'<button type=submit class=cta>确认执行重命名</button></form>' if ren else "")
    fopts = (f'<option value="all"{" selected" if folder == "all" else ""}>全部文件夹</option>'
             f'<option value="__root__"{" selected" if folder == "__root__" else ""}>未分类</option>'
             + folder_options(folder))
    _my, _mm = ym_options()
    page = (NORMALIZE_TPL
            .replace("__FOLDER_OPTS__", fopts)
            .replace("__MYEARS__", _my)
            .replace("__MMONTHS__", _mm)
            .replace("__SCOPE__", scope)
            .replace("__NOTE__", note)
            .replace("__WARNBOX__", warnbox)
            .replace("__NREN__", str(len(ren)))
            .replace("__NSKIP__", str(len(skip)))
            .replace("__RENBOX__", renbox)
            .replace("__SKIPSEC__", skipsec)
            .replace("__GOBTN__", gobtn)
            .replace("__BACK__", f"folder={quote(folder)}"))
    return no_store(Response(page, mimetype="text/html"))

@app.post("/admin/normalize/run")
def admin_normalize_run():
    """执行批量规范化(预览页确认后触发); 完成后回管理页并弹窗摘要。
    只接受 POST: 改的是真实文件名, 不能被 GET 预取误触发。"""
    if not is_admin():
        abort(401)
    folder = norm_folder(request.form.get("folder"))
    pairs = load_roster_pairs()
    done, kept = 0, 0
    for rel, fn, p in folder_files(folder):
        new, why = normalize_plan(fn, pairs, p)
        if new:
            os.rename(p, os.path.join(os.path.dirname(p), new))
            done += 1
        else:
            kept += 1
    msg = f"文件名规范化完成：重命名 {done} 个，保持不变 {kept} 个。"
    return redirect(f"/admin?folder={quote(folder)}"
                    f"&warn={quote(msg)}")

def resolve_rel(rel: str):
    """把 'folder/name' 或 'name' 解析为安全绝对路径; 非法返回 None"""
    parts = [s for s in (rel or "").split("/") if s]
    if len(parts) == 1:
        name = safe_name(parts[0])
        p = os.path.join(UPLOAD_DIR, name)
    elif len(parts) == 2:
        d = safe_name(parts[0])
        name = safe_name(parts[1])
        if d not in list_folders():
            return None
        p = os.path.join(UPLOAD_DIR, d, name)
    else:
        return None
    return p if os.path.isfile(p) else None

@app.get("/admin/download/<path:rel>")
def admin_download(rel):
    if not is_admin():
        abort(401)
    p = resolve_rel(rel)
    if not p:
        abort(404)
    return send_file(p, as_attachment=True)

@app.post("/admin/delete")
def admin_delete():
    """删除单个文件。只接受 POST + 表单: 原来的 GET 链接会被浏览器预取/
    扫描器跟随, 一次误访问就真的把文件删了。"""
    if not is_admin():
        abort(401)
    rel = (request.form.get("rel") or "").strip()
    p = resolve_rel(rel)
    if p:
        os.remove(p)
    # 删除后直接回到原筛选状态的管理页, 不停留
    folder = norm_folder(request.form.get("folder"))
    return redirect(f"/admin?folder={quote(folder)}")

def _hold_awake():
    """(仅 macOS) 服务运行时顺手持有「禁止空闲睡眠」断言(caffeinate -i -s -w 本进程 PID):
    只要本服务活着, Mac 就不会因为空闲而睡眠; 服务一停, caffeinate 随之退出,
    断言自动释放, 系统恢复默认睡眠策略。不依赖 sudo、不改系统电源设置。
    注意: 断言拦不住「合盖睡眠」——夜里盖盖子仍会睡(那需要 pmset disablesleep)。
    其它系统(Windows/Linux)没有 caffeinate, 直接跳过, 不影响启动。"""
    import sys
    if sys.platform != "darwin":
        return
    exe = "/usr/bin/caffeinate"
    if not os.path.exists(exe):
        return
    try:
        import subprocess
        subprocess.Popen(
            [exe, "-i", "-s", "-w", str(os.getpid())],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def _ensure_cert(cert: str, key: str) -> bool:
    """确保自签名证书存在：没有就尝试用系统 openssl 生成。
    生成失败（未装 openssl / 无权限）返回 False，由调用方决定是否退回 HTTP。"""
    if os.path.exists(cert) and os.path.exists(key):
        return True
    if not shutil.which("openssl"):
        return False
    import subprocess
    os.makedirs(os.path.dirname(os.path.abspath(cert)) or ".", exist_ok=True)
    try:
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", key, "-out", cert, "-days", "3650",
             "-subj", "/CN=localhost"],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return False
    return os.path.exists(cert) and os.path.exists(key)


# ==================== JSON API (schema 1) ====================
# 供 Android App 调用的纯 JSON 接口。只做序列化与鉴权,
# 业务逻辑全部复用上面的函数, 不改动任何现有 HTML 路由。
API_SCHEMA = 1


def _api(data, status=200):
    return Response(json.dumps(data, ensure_ascii=False),
                    status=status, mimetype="application/json")


def _err(code, msg, status=400):
    return _api({"ok": False, "error": {"code": code, "message": msg}}, status)


def _api_token():
    h = request.headers.get("Authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return (request.headers.get("X-Token") or
            request.values.get("token") or "").strip()


def _admin_guard():
    """管理接口统一鉴权: 只认登录 Cookie; 通过返回 None, 失败返回 JSON 401"""
    if not is_admin():
        return _err("unauthorized", "请先登录管理员账号", 401)
    return None


def _safe_path(rel_path: str):
    """把 uploads/xxx 或 xxx/yyy 解析成绝对路径, 并挡住路径穿越"""
    raw = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    if not raw:
        return None
    full = os.path.abspath(os.path.join(UPLOAD_DIR, raw))
    if not full.startswith(os.path.abspath(UPLOAD_DIR) + os.sep):
        return None
    return full


@app.get("/api/ping")
def api_ping():
    return _api({"ok": True, "schema": API_SCHEMA,
                 "app": "homework-dropbox", "time": int(time.time())})


@app.get("/api/folders")
def api_folders():
    """文件夹列表(含创建年月与文件数)+ 出现过的年份"""
    out = []
    _extmap = load_folder_exts()
    for d in list_folders():
        try:
            cnt = sum(1 for x in os.listdir(os.path.join(UPLOAD_DIR, d))
                      if os.path.isfile(os.path.join(UPLOAD_DIR, d, x))
                      and not x.startswith("."))
        except OSError:
            cnt = 0
        out.append({"name": d, "ym": folder_ym(d), "count": cnt,
                    "deadline": deadline_md(d),
                    "dlYm": deadline_ym(d),
                    "deadlineTs": deadline_ts(d),
                    "closed": folder_closed(d),
                    "allowedExt": _extmap.get(d, [])})
    years = sorted({f["ym"][:4] for f in out if f["ym"]}, reverse=True)
    return _api({"ok": True, "folders": out, "years": years,
                 "defaultFolder": default_folder()})


@app.get("/api/meta")
def api_meta():
    """同学端首屏需要的公共信息: 公告 / 上限 / 模板 / 班级"""
    cfg = load_config()
    ann = load_announcement()
    return _api({"ok": True,
                 "announcement": ann or {},
                 "defaultClass": load_default_class(),
                 "template": cfg["template"],
                 "recognize": bool(cfg.get("recognize")),
                 "normalize": bool(cfg.get("normalize")),
                 "maxMb": cfg["max_mb"], "maxFiles": 1})


@app.get("/api/names")
def api_names():
    """名单(姓名 + 班级), 供 App 选姓名用。
    注意: 不下发学号 —— 匿名客户端拿到 学号+姓名 就能拼出规范化文件名,
    配合任何下载入口即可定位到具体某人的作业。学号只在带令牌的管理接口里出现。"""
    triples = []
    try:
        triples = parse_roster_full(open(ROSTER_FILE, encoding="utf-8").read())
    except OSError:
        pass
    dflt = load_default_class()
    names = [{"name": n, "cls": (c or dflt)} for n, _s, c in triples]
    return _api({"ok": True, "names": names, "total": len(names)})


@app.post("/api/upload/check")
def api_upload_check():
    """上传前查重: 与网页版完全同源"""
    folder = (request.form.get("folder") or "").strip()[:64]
    if folder:
        folder = safe_name(folder)
        if folder not in list_folders():
            return _err("folder_not_found", "文件夹不存在", 404)
    target = os.path.join(UPLOAD_DIR, folder) if folder else UPLOAD_DIR
    name = safe_name(request.form.get("name") or "")
    if not name:
        return _err("bad_name", "缺少文件名")
    pairs = load_roster_pairs()
    chosen = (request.form.get("chosen") or "").strip()[:32]
    who = identity_of(name, pairs, chosen)
    existing = [os.path.basename(p) for p in student_files_in(target, name, pairs, chosen)]
    return _api({"ok": True, "dup": bool(existing),
                 "student": who[0] if who else "",
                 "existing": existing, "new": name})


@app.post("/api/upload")
def api_upload():
    """上传(与网页 /upload 同逻辑), 额外返回是否改名"""
    if upload_content_length_exceeded():
        return _err("too_large", "文件过大，服务器拒绝接收", 413)
    f = request.files.get("file")
    if not f or not f.filename:
        return _err("no_file", "没有收到文件")
    folder = (request.form.get("folder") or "").strip()[:64]
    if not folder:
        return _err("no_folder", "请先选择文件夹")
    folder = safe_name(folder)
    if folder not in list_folders():
        return _err("folder_not_found", "文件夹不存在", 404)
    if not is_admin() and folder_closed(folder):
        return _err("deadline", f"该文件夹已于 {deadline_md(folder)} 截止，不能再上传", 403)
    target = os.path.join(UPLOAD_DIR, folder)
    name = safe_name(f.filename)
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if ext in BLOCKED_EXT:
        return _err("bad_ext", "不支持的文件类型：." + ext, 400)
    if not is_admin():
        _exts = load_folder_exts().get(folder, [])
        if _exts and ("." + ext) not in _exts:
            return _err("bad_ext", ext_reject_msg(_exts, ext), 400)
    _ok, _real = validate_content(f, ext)
    if not _ok:
        return _err("bad_content", content_reject_msg(_real, ext), 400)
    _stem, _ = os.path.splitext(name)
    if ext:
        name = _stem + "." + ext
    chosen = (request.form.get("chosen") or "").strip()[:32]
    replace_mode = (request.form.get("replace") or "") == "1"
    path = os.path.join(target, name)
    pairs = load_roster_pairs()
    dups = student_files_in(target, name, pairs, chosen)
    if dups and not replace_mode:
        first = os.path.basename(dups[0])
        return _api({
            "ok": False,
            "error": {"code": "duplicate",
                      "message": f"你已经在该文件夹上传了「{first}」，请问该新文件要如何处理？"},
            "duplicate": {"new": name,
                          "existing": [os.path.basename(x) for x in dups]}
        }, 409)
    if replace_mode:
        for pf in dups:
            try:
                os.remove(pf)
            except OSError:
                pass
    elif os.path.exists(path):
        stem, ext = os.path.splitext(name)
        n = 1
        while os.path.exists(path):
            name = f"{stem}({n}){ext}"
            path = os.path.join(target, name)
            n += 1
    if upload_size_exceeded(f):
        return _err("too_large", "文件过大，服务器拒绝接收", 413)
    f.save(path)
    final = auto_normalize(target, name, chosen)
    return _api({"ok": True, "name": final, "renamed": final != name,
                 "folder": folder})


@app.post("/api/login")
def api_login():
    """App 登录: 账号固定 admin, 校验密码 = 管理令牌"""
    ip = client_ip()
    now = time.time()
    fails = {k: [t for t in v if now - t < LOGIN_WINDOW]
             for k, v in _fail_load().items() if isinstance(v, list)}
    hist = fails.get(ip, [])
    if len(hist) >= LOGIN_MAX_FAIL:
        return _err("too_many_attempts", "尝试次数过多，请 1 分钟后再试", 429)
    pwd = (request.form.get("password") or "").strip()
    if pwd and pwd == ADMIN_TOKEN:
        fails.pop(ip, None)
        _fail_save(fails)
        resp = _api({"ok": True, "account": "admin"})
        resp.set_cookie("hw_admin", _admin_session(), max_age=30 * 86400,
                        httponly=True, samesite="Lax", secure=request.is_secure)
        return resp
    hist.append(now)
    fails[ip] = hist
    _fail_save(fails)
    return _err("bad_password", "密码错误", 401)


@app.get("/api/admin/files")
def api_admin_files():
    """文件列表; 支持 folder / 关键词 q / 分页"""
    g = _admin_guard()
    if g:
        return g
    folder = norm_folder(request.args.get("folder"))
    q = (request.args.get("q") or "").strip().lower()
    try:
        limit = max(1, min(500, int(request.args.get("limit") or 200)))
    except ValueError:
        limit = 200
    try:
        offset = max(0, int(request.args.get("offset") or 0))
    except ValueError:
        offset = 0
    rows = []
    for rel, fn, p, mt, sz in iter_all_files():
        if not match_folder(rel, folder):
            continue
        if q and not all(k in fn.lower() for k in q.split()):
            continue
        rows.append({"rel": rel, "name": fn, "path": (rel + "/" + fn) if rel else fn,
                     "size": sz, "mtime": int(mt)})
    total = len(rows)
    page = rows[offset:offset + limit]
    return _api({"ok": True, "folder": folder, "total": total,
                 "offset": offset, "limit": limit, "files": page})


@app.delete("/api/admin/file")
@app.post("/api/admin/file/delete")
def api_admin_delete():
    g = _admin_guard()
    if g:
        return g
    rel = request.values.get("path") or ""
    full = _safe_path(rel)
    if not full or not os.path.isfile(full):
        return _err("not_found", "文件不存在", 404)
    try:
        os.remove(full)
    except OSError:
        return _err("delete_failed", "删除失败", 500)
    return _api({"ok": True})


@app.get("/api/admin/download")
def api_admin_download():
    g = _admin_guard()
    if g:
        return g
    rel = request.values.get("path") or ""
    full = _safe_path(rel)
    if not full or not os.path.isfile(full):
        return _err("not_found", "文件不存在", 404)
    resp = send_file(full, as_attachment=True,
                     download_name=os.path.basename(full))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.get("/api/admin/zip")
def api_admin_zip():
    g = _admin_guard()
    if g:
        return g
    folder = norm_folder(request.args.get("folder"))
    fs = folder_files(folder)
    if not fs:
        return _err("empty", "该文件夹下没有文件", 404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, fn, p in fs:
            z.write(p, (rel + "/" + fn) if rel else fn)
    buf.seek(0)
    tag = "全部" if folder == "all" else (folder if folder != "__root__" else "未分类")
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name="作业_%s_%s.zip" % (tag, today_str()))


@app.get("/api/admin/report")
def api_admin_report():
    """核对报告: 应交 / 已交 / 未交 / 免交 / 无法识别"""
    g = _admin_guard()
    if g:
        return g
    folder = norm_folder(request.args.get("folder"))
    if folder in ("all", "__root__"):
        return _err("bad_folder", "核对必须指定具体文件夹")
    roster = load_roster()
    pairs = load_roster_pairs()
    files = [(rel, fn, p, mt, sz) for rel, fn, p, mt, sz in iter_all_files()
             if match_folder(rel, folder)]
    submitted, matched, unknown = match_roster(roster, files, pairs)
    exempt = exempt_of(folder, roster)
    exset = set(exempt)
    effective = [x for x in roster if x not in exset]
    ok = [x for x in effective if x in submitted]
    miss = [x for x in effective if x not in submitted]
    return _api({"ok": True, "folder": folder,
                 "total": len(effective), "submitted": len(ok),
                 "missing": len(miss), "exempt": exempt,
                 "missingNames": miss,
                 "submittedNames": ok,
                 "unknown": [{"rel": r, "name": f} for r, f in unknown]})


@app.post("/api/admin/exempt")
def api_admin_exempt():
    g = _admin_guard()
    if g:
        return g
    folder = norm_folder(request.values.get("folder"))
    if folder in ("all", "__root__"):
        return _err("bad_folder", "免交名单只能按具体文件夹设置")
    names = request.values.getlist("names") or []
    data = load_exempt()
    data[folder] = [str(n).strip() for n in names if str(n).strip()]
    save_exempt(data)
    return _api({"ok": True, "exempt": data[folder]})


@app.get("/api/admin/settings")
def api_admin_get_settings():
    g = _admin_guard()
    if g:
        return g
    cfg = load_config()
    return _api({"ok": True,
                 "recognize": bool(cfg.get("recognize")),
                 "normalize": bool(cfg.get("normalize")),
                 "template": cfg["template"],
                 "maxMb": cfg["max_mb"], "maxFiles": 1,
                 "defaultClass": load_default_class(),
                 "folderTemplates": load_folder_tpls(),
                 "folderDeadlines": load_folder_deadlines(),
                 "folderExts": load_folder_exts()})


@app.post("/api/admin/settings")
def api_admin_save_settings():
    g = _admin_guard()
    if g:
        return g
    cfg = load_config()
    if "recognize" in request.form:
        cfg["recognize"] = request.form.get("recognize") in ("1", "true", "on")
    if "normalize" in request.form:
        cfg["normalize"] = request.form.get("normalize") in ("1", "true", "on")
    if not cfg["recognize"]:
        cfg["normalize"] = False
    tpl = (request.form.get("template") or "").strip()[:120]
    if tpl and template_valid(tpl):
        cfg["template"] = tpl
    if "maxMb" in request.form:
        cfg["max_mb"] = _clamp(request.form.get("maxMb"), 10, 2048, cfg["max_mb"])
    save_config(cfg)
    if "defaultClass" in request.form:
        save_default_class(request.form.get("defaultClass") or "")
    return _api({"ok": True, "settings": load_config()})


@app.get("/api/admin/roster")
def api_admin_roster():
    g = _admin_guard()
    if g:
        return g
    try:
        triples = parse_roster_full(open(ROSTER_FILE, encoding="utf-8").read())
    except OSError:
        triples = []
    dflt = load_default_class()
    return _api({"ok": True,
                 "people": [{"name": n, "sid": s, "cls": c or dflt}
                            for n, s, c in triples]})


@app.post("/api/admin/roster")
def api_admin_roster_save():
    g = _admin_guard()
    if g:
        return g
    triples = parse_roster_full(request.form.get("text") or "")
    with open(ROSTER_FILE, "w") as f:
        f.write("\n".join((f"{n}\t{s}\t{c}" if c else (f"{n}\t{s}" if s else n))
                          for n, s, c in triples))
    return _api({"ok": True, "count": len(triples)})


@app.get("/api/admin/folders")
def api_admin_folders():
    g = _admin_guard()
    if g:
        return g
    _extmap = load_folder_exts()
    out = [{"name": d, "ym": folder_ym(d),
            "tpl": load_folder_tpls().get(d, ""),
            "deadline": deadline_md(d),
            "deadlineTs": deadline_ts(d),
            "closed": folder_closed(d),
            "ext": ",".join(_extmap.get(d, []))} for d in list_folders()]
    return _api({"ok": True, "folders": out})


@app.post("/api/admin/folders")
def api_admin_folder_add():
    g = _admin_guard()
    if g:
        return g
    name = safe_name((request.form.get("name") or "").strip())[:32]
    if not name:
        return _err("bad_name", "文件夹名不能为空")
    if name in list_folders():
        return _err("exists", "文件夹已存在", 409)
    os.makedirs(os.path.join(UPLOAD_DIR, name), exist_ok=True)
    set_folder_meta(name)
    return _api({"ok": True, "name": name, "ym": folder_ym(name)})


@app.post("/api/admin/folders/rename")
def api_admin_folder_rename():
    g = _admin_guard()
    if g:
        return g
    old = safe_name((request.form.get("old") or "").strip())[:32]
    new = safe_name((request.form.get("new") or "").strip())[:32]
    if not old or not new or old == new:
        return _err("bad_name", "名称不合法")
    if old not in list_folders():
        return _err("not_found", "原文件夹不存在", 404)
    if new in list_folders():
        return _err("exists", "目标名称已存在", 409)
    os.rename(os.path.join(UPLOAD_DIR, old), os.path.join(UPLOAD_DIR, new))
    rename_folder_meta(old, new)
    move_folder_rules(old, new)
    return _api({"ok": True, "name": new})


@app.delete("/api/admin/folders")
@app.post("/api/admin/folders/delete")
def api_admin_folder_delete():
    g = _admin_guard()
    if g:
        return g
    name = safe_name((request.values.get("name") or "").strip())[:32]
    if name not in list_folders():
        return _err("not_found", "文件夹不存在", 404)
    shutil.rmtree(os.path.join(UPLOAD_DIR, name), ignore_errors=True)
    drop_folder_meta(name)
    drop_folder_rules(name)
    return _api({"ok": True})


@app.post("/api/admin/templates")
def api_admin_template():
    """设置/清除某个文件夹的专属命名模板"""
    g = _admin_guard()
    if g:
        return g
    folder = safe_name((request.form.get("folder") or "").strip())[:64]
    tpl = (request.form.get("template") or "").strip()[:120]
    if folder not in list_folders():
        return _err("not_found", "文件夹不存在", 404)
    if tpl and not template_valid(tpl):
        return _err("bad_template", "模板必须包含 班级/姓名/学号/文件名称/日期 之一，且不能含非法字符")
    tpls = load_folder_tpls()
    if tpl:
        tpls[folder] = tpl
    else:
        tpls.pop(folder, None)
    save_folder_tpls(tpls)
    return _api({"ok": True, "folder": folder, "template": tpl})


@app.post("/api/admin/announcement")
def api_admin_announcement():
    g = _admin_guard()
    if g:
        return g
    text = (request.form.get("text") or "").strip()
    save_announcement("" if request.form.get("clear") in ("1", "true") else text)
    return _api({"ok": True, "announcement": load_announcement() or {}})


@app.post("/api/admin/normalize/preview")
def api_admin_norm_preview():
    g = _admin_guard()
    if g:
        return g
    folder = norm_folder(request.form.get("folder"))
    if folder in ("all", "__root__"):
        return _err("bad_folder", "请指定具体文件夹")
    pairs = load_roster_pairs()
    cfg = load_config()
    if not (cfg.get("normalize") and cfg.get("recognize")):
        return _err("disabled", "自动规范化已在设置里关闭")
    ren, skip = [], []
    for rel, fn, p in folder_files(folder):
        new, why = normalize_plan(fn, pairs, p)
        if new:
            ren.append({"from": fn, "to": new, "rel": rel})
        else:
            skip.append({"name": fn, "reason": REASON_TXT.get(why, why)})
    return _api({"ok": True, "rename": ren, "skip": skip,
                 "renameCount": len(ren)})


@app.post("/api/admin/normalize/run")
def api_admin_norm_run():
    g = _admin_guard()
    if g:
        return g
    folder = norm_folder(request.form.get("folder"))
    if folder in ("all", "__root__"):
        return _err("bad_folder", "请指定具体文件夹")
    pairs = load_roster_pairs()
    done = 0
    for rel, fn, p in folder_files(folder):
        new, why = normalize_plan(fn, pairs, p)
        if new:
            os.rename(p, os.path.join(os.path.dirname(p), new))
            done += 1
    return _api({"ok": True, "renamed": done})


if __name__ == "__main__":
    import argparse
    import ssl

    ap = argparse.ArgumentParser(
        description="作业收集箱 · Homework Dropbox（免账号、盲传式作业收集）")
    ap.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"),
                    help="监听地址，默认 0.0.0.0（局域网可访问）；只给本机用可设 127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")),
                    help="监听端口，默认 8080（也可用环境变量 PORT）")
    ap.add_argument("--cert", default=os.environ.get("CERT_FILE",
                                                    os.path.join(DATA_DIR, "cert.pem")),
                    help="证书路径（PEM），默认 <数据目录>/cert.pem")
    ap.add_argument("--key", default=os.environ.get("KEY_FILE",
                                                   os.path.join(DATA_DIR, "key.pem")),
                    help="私钥路径（PEM），默认 <数据目录>/key.pem")
    ap.add_argument("--http", action="store_true",
                    default=os.environ.get("HTTPS", "1").strip() in ("0", "false", "no", "off"),
                    help="以 HTTP 启动（默认 HTTPS；没有证书又装不了 openssl 时会自动退回 HTTP）")
    args = ap.parse_args()

    _hold_awake()

    ctx = None
    if not args.http:
        if _ensure_cert(args.cert, args.key):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(args.cert, args.key)
        else:
            print("[提示] 没有证书，且未找到 openssl 无法自动生成，已退回 HTTP 模式。",
                  "生产环境建议用反向代理（Nginx/Caddy）配正式证书。")

    scheme = "https" if ctx else "http"
    show_host = "localhost" if args.host in ("0.0.0.0", "::") else args.host
    print("\n" + "=" * 58)
    print(f"  作业收集箱已启动：{scheme}://{show_host}:{args.port}/")
    print(f"  管理页：{scheme}://{show_host}:{args.port}/admin")
    print(f"  数据目录：{DATA_DIR}")
    print(f"  管理令牌：{TOKEN_FILE}")
    print("=" * 58 + "\n")
    app.run(host=args.host, port=args.port, debug=False,
            ssl_context=ctx, threaded=True)
