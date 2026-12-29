# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile a native plugin's C on its own, with stand-ins for Phoenix (tests/test_native_*.py)."""

import os
import pathlib
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
NATIVE = ROOT / "preload" / "native"
CC = next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)


def function(src, name):
    """The text of `static ... name(...) {...}`."""
    m = re.search(r"^static [^\n;]*\b" + re.escape(name) + r"\(", src, re.M)
    assert m, name
    i, depth = src.index("{", m.end()), 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[m.start() : j + 1]
    raise AssertionError(name)


CORE = ROOT / "preload" / "core"
LOCK = (CORE / "lock.h").read_text(encoding="utf-8")
# where a theme's colours are
THEME = (CORE / "theme.h").read_text(encoding="utf-8").replace("#pragma once\n", "")
# each thread's own variables and the texts kept for good
KEEP = (
    "#include <stdint.h>\n#include <string.h>\n"
    + function((CORE / "image.c").read_text(encoding="utf-8"), "fnv1a")
    + "\n"
    + (CORE / "keep.c").read_text(encoding="utf-8")
)
# nf_changed(), nf_get() and friends
FILES = "int getpid(void);\n" + KEEP + (CORE / "files.c").read_text(encoding="utf-8")


# a Phoenix whose tables are compiled in
KNOWN = r"""
#define found_in_use 0
#define found_few 0
__attribute__((unused)) static const int USUAL, *layout = &USUAL;
static int on_its_own(const char *name) { (void)name; return 1; }
static void use_set(int i) { (void)i; }
static const char *table_version(void) { return B->version; }
struct fn { uintptr_t addr; size_t len; uint64_t fnv; };
static int here(struct fn *f) { return f->addr != 0; }
static int patch_here(uintptr_t *addr, uint8_t *from, uint8_t *to, size_t n) { return *addr && from && to && n; }
"""


def struct(src, name):
    i = src.index(f"struct {name} {{")
    return src[i : src.index("\n};", i) + 3]


def _header(name):
    text = (NATIVE / name).read_text(encoding="utf-8")
    return re.sub(r'^#(include ".*|pragma once)\n', "", text, flags=re.M)


# Phoenix's rows: a row's props hold its label. off: one plugin that's switched off.
MENU = (
    "#include <stdint.h>\n#include <string.h>\n#include <assert.h>\n"
    + FILES
    + r"""
#define NATIVE_MAC 0
#define LOG(...) do {} while (0)
#define CALL_OUT(f, out, ...) (f)((out), __VA_ARGS__)
#define CM_HOOK static __attribute__((used))
#define CM_NAME "ContextMenuAPI"
#define RUST_ALLOC 0
typedef uint8_t buf[0x800] __attribute__((aligned(16)));
typedef void *(*alloc_fn)(size_t size, size_t align);
static void *rust_alloc(size_t size, size_t align) { (void)align; return malloc(size); }
#define at(what) rust_alloc
static const char *folder, *off = "";
static char requests_path[600];
static void cr_path(char *out, size_t n, const char *file) { snprintf(out, n, "%s/%s", folder, file); }
__attribute__((unused)) REQUESTS_OPEN
static const char *kept(const char *s) { return strcpy(malloc(strlen(s) + 1), s); }
static int native_on(const char *name) { return strcmp(name, off) != 0; }
static void *icon_list(void) { return NULL; }
static uint16_t icon_named(const char *name, uint16_t none) { (void)name; return none; }
static void text(uint8_t *out, const char *s) { memcpy(out, &s, sizeof s); }
""".replace("REQUESTS_OPEN", function((CORE / "state.c").read_text(encoding="utf-8"), "requests_open"))
    + _header("viewer.h")
    + _header("menu_entries.h").replace("icon_list()[0]", "1")
    + r"""
static void *props(void *out, const void *label, uint32_t a, uint32_t b) {
    (void)a, (void)b;
    memset(out, 0, ME_PROPS_SIZE);
    return memcpy(out, label, 8);
}
static void *with_id(void *out, const void *item, const char *id, size_t len) {
    (void)id, (void)len;
    return memcpy(out, item, ME_ITEM);
}
static void grow(void *vec) {
    struct me_vec *v = vec;
    v->cap = v->cap * 2 + 4;
    v->ptr = realloc(v->len ? v->ptr : NULL, v->cap * ME_ITEM);
}
"""
)


def defines(src, *names):
    return "\n".join(re.search(r"^#define " + n + r"\b.*$", src, re.M).group(0) for n in names)


# the real builds have windows/native_libc.h and the st_mtim line in preload/oncord_native.c
COMPAT = r"""
#define _GNU_SOURCE
#define __USE_MINGW_ANSI_STDIO 1   // MinGW: C99 printf (%zu, %llu), whichever C runtime it links
#define NF_RECHECK_MS 0   // tests rewrite files faster than the per-frame look
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <sys/stat.h>
#ifdef __APPLE__
#define st_mtim st_mtimespec
#endif
#ifdef _WIN32
// MinGW's C library has _putenv_s only; an empty value removes the variable
static inline int oc_setenv(const char *name, const char *value, int overwrite) {
    return overwrite || !getenv(name) ? _putenv_s(name, value) : 0;
}
#define setenv oc_setenv
#define unsetenv(name) _putenv_s(name, "")
struct oc_stat { struct timespec st_mtim; long long st_size; };
static inline int oc_stat(const char *path, struct oc_stat *out) {
    struct _stat64 st;
    if (_stat64(path, &st)) return -1;
    out->st_mtim.tv_sec = st.st_mtime;
    out->st_mtim.tv_nsec = 0;
    out->st_size = st.st_size;
    return 0;
}
#undef stat
#define stat oc_stat
static inline long long oc_getline(char **line, size_t *cap, FILE *f) {
    size_t n = 0;
    for (int c; (c = fgetc(f)) != EOF;) {
        if (n + 2 > *cap) *line = realloc(*line, *cap = *cap ? *cap * 2 : 256);
        (*line)[n++] = (char)c;
        if (c == '\n') break;
    }
    if (n) (*line)[n] = 0;
    return n ? (long long)n : -1;
}
#define getline oc_getline
#endif
#line 1
"""


# page_new(): memory that crashes whoever touches it after page_gone(). mem_read() as preload/core has it, for tests
# that need such memory. Windows' functions are declared here, as windows.h has names the plugins use.
PAGES = r"""
#include <stdint.h>
#ifdef _WIN32
extern void *__attribute__((ms_abi)) VirtualAlloc(void *, size_t, uint32_t, uint32_t);
extern int __attribute__((ms_abi)) VirtualProtect(void *, size_t, uint32_t, uint32_t *);
extern int __attribute__((ms_abi)) ReadProcessMemory(void *, const void *, void *, size_t, size_t *);
static uint8_t *page_new(void) { return VirtualAlloc(NULL, 4096, 0x3000, 4); }   // reserve and commit, read and write
static void page_gone(void *page) {
    uint32_t was;
    if (!VirtualProtect(page, 4096, 1, &was)) abort();   // PAGE_NOACCESS
}
static int mem_read(void *out, const void *p, size_t n) {
    size_t got = 0;
    return ReadProcessMemory((void *)-1, p, out, n, &got) && got == n;
}
#else
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/uio.h>
long syscall(long, ...);
static uint8_t *page_new(void) {
    void *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED) abort();
    return page;
}
static void page_gone(void *page) {
    if (mprotect(page, 4096, PROT_NONE)) abort();
}
static int mem_read(void *out, const void *p, size_t n) {
    struct iovec to = {out, n}, from = {(void *)(uintptr_t)p, n};
    return syscall(SYS_process_vm_readv, syscall(SYS_getpid), &to, 1UL, &from, 1UL, 0UL) == (long)n;
}
#endif
"""


SANITIZERS = {
    "address": ("-fsanitize=address,undefined,float-cast-overflow", "-fno-sanitize-recover=all"),
    "thread": ("-fsanitize=thread",),
    "none, but fast": ("-O2",),  # as the real library is built
}


_told = []


def no_compiler():
    """Says once that the C wasn't tested. GitHub's runs always have a compiler, so without one they fail."""
    assert not os.environ.get("GITHUB_ACTIONS"), "no C compiler, but GitHub's runs have to test the C too"
    if not _told:
        _told.append(True)
        print("skipped: no C compiler here, so the C part wasn't tested")


def fixed_addresses():
    """In front of a program with a sanitizer: with random addresses its start can hang on some systems (ARM)."""
    fixed = ["setarch", "-R"]
    works = shutil.which(fixed[0]) and not subprocess.run([*fixed, "true"], capture_output=True).returncode
    return fixed if works else []


def stuck(exe, sanitizer):
    """Where a program that never ends is: with this signal the sanitizer writes that down."""
    p = subprocess.Popen([*fixed_addresses(), str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        said = p.communicate(timeout=20)[0]
    except subprocess.TimeoutExpired:
        p.send_signal(signal.SIGSEGV)
        try:
            said = p.communicate(timeout=20)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            said = p.communicate()[0]
    return f"{sanitizer} sanitizer, exit {p.returncode}: {' '.join(said[:3000].decode(errors='replace').split())}"


def run(code, *args, stdin=None, sanitizer=None, may_hang=False):
    """Returns stdout, or None without a compiler (or one with that sanitizer).
    may_hang: on Linux with ARM the sanitizer itself may get stuck. Only for code that ran there without it."""
    if not CC:
        return no_compiler()
    if sanitizer and not has_sanitizer(sanitizer):
        return None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t"
        c.write_text(COMPAT + code, encoding="utf-8")
        flags = ["-O1", "-g", *SANITIZERS[sanitizer]] if sanitizer else []
        maths = [] if sys.platform == "win32" else ["-lm"]
        subprocess.run(
            [CC, "-std=gnu11", "-Wall", "-Wno-unused-function", *flags, "-o", str(exe), str(c), *maths], check=True
        )
        before = fixed_addresses() if sanitizer else []
        # Windows would read their output in its ANSI code page
        try:
            done = subprocess.run(
                [*before, str(exe), *map(str, args)],
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
        except subprocess.TimeoutExpired as e:
            if may_hang and sys.platform == "linux" and platform.machine() == "aarch64":
                print("skipped: the sanitizer got stuck.", stuck(exe, sanitizer))
                return None
            said = [(part or b"")[-1500:] for part in (e.stdout, e.stderr)]
            raise AssertionError(f"no end after 120 s, sanitizer: {sanitizer}, it said: {said}") from None
        assert done.returncode == 0, f"exit {done.returncode}\n{done.stdout[-2000:]}\n{done.stderr[-4000:]}"
        return done.stdout


def has_sanitizer(name):
    """Linux only: elsewhere they need more than the compiler."""
    if sys.platform != "linux":
        return False
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        exe = str(pathlib.Path(d) / "t")
        built = subprocess.run(
            [CC, *SANITIZERS[name], "-xc", "-", "-o", exe], input=b"int main(void) { return 0; }", capture_output=True
        )
        if built.returncode:
            return False
        return not subprocess.run([*fixed_addresses(), exe], capture_output=True, timeout=60).returncode
