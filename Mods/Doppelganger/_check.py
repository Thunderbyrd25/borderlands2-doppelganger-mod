"""
Pre-deploy static check: every name a function reads must be resolvable.

Exists because I have now shipped THREE separate NameErrors into this mod
(USE_SUICIDE_ON_CLEANUP, _phase, drained_last), each of which cost a full
in-game test cycle and, worse, produced symptoms that looked exactly like the
engine crash we were chasing; a hook that raises every tick aborts cleanup,
and the game falls over for reasons that have nothing to do with the theory
being tested. An invalid test is more expensive than no test.

The earlier version of this check only looked at names that LOOKED like
constants (UPPER_CASE, _private, Capitalised), which is precisely why
`drained_last` sailed through. This one checks every load.

Usage:  python _check.py <file.py> [...]
"""

import ast
import os
import builtins
import sys


def undefined_names(path: str) -> list[str]:
    tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)

    module_level: set[str] = set(dir(builtins))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            module_level |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            module_level.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            module_level.add(node.name)
        elif isinstance(node, ast.Import):
            module_level |= {(a.asname or a.name).split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            module_level |= {(a.asname or a.name) for a in node.names}

    problems: list[str] = []
    # A @hook decorator on anything but a 4-parameter (obj, args, ret, func)
    # callback: happened when a helper was inserted between a decorator and
    # the function it belonged to, turning the helper into a HookType object.
    for func in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        for dec in func.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            dec_name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
            if dec_name == "hook" and len(func.args.args) != 4:
                problems.append(f"{path}:{func.lineno}: @hook on {func.name}() which has {len(func.args.args)} params, not 4")
    for func in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        local: set[str] = set()
        args = func.args
        for group in (args.posonlyargs, args.args, args.kwonlyargs):
            local |= {a.arg for a in group}
        for extra in (args.vararg, args.kwarg):
            if extra is not None:
                local.add(extra.arg)

        for node in ast.walk(func):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    local |= {n.id for n in ast.walk(t) if isinstance(n, ast.Name)}
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                local |= {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                local |= {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
            elif isinstance(node, ast.comprehension):
                local |= {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                local |= set(node.names)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                local.add(node.name)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                local |= {n.id for n in ast.walk(node.optional_vars) if isinstance(n, ast.Name)}
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                local |= {(a.asname or a.name).split(".")[0] for a in node.names}
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                # Nested defs and lambdas: their own name, and their parameters,
                # which are perfectly legal reads inside their bodies. Without
                # this every nested helper's args looked undefined.
                if node is not func and hasattr(node, "name"):
                    local.add(node.name)
                inner = node.args
                for group in (inner.posonlyargs, inner.args, inner.kwonlyargs):
                    local |= {a.arg for a in group}
                for extra in (inner.vararg, inner.kwarg):
                    if extra is not None:
                        local.add(extra.arg)

        known = module_level | local
        for node in ast.walk(func):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in known:
                problems.append(f"{path}:{node.lineno}: {func.name}() reads undefined '{node.id}'")
    return problems


# Known false positives: names bound by a comprehension or an outer `with`/`for` that this walker
# does not follow. Listed so a real one stands out instead of being lost in them.
KNOWN = {('assets.py', '_command', 'unrealsdk'),
         ('assets.py', '_load', 'upkinflate'),
         ('assets.py', '_log', 'unrealsdk'),
         ('assets.py', '_tfc_read', 'upkinflate'),
         ('assets.py', 'flush_log', 'unrealsdk'),
         ('customs.py', '_load_table', '__file__'),
         ('customs.py', '_load_unlocks', '__file__'),
         ('customs.py', '_missing_defaults', 'HEAD_SLOT'),
         ('customs.py', '_missing_defaults', 'SKIN_SLOT'),
         ('diag.py', 'wrapper', 'inner'),
         ('diag.py', 'wrapper', 'label'),
         ('digijack.py', 'running', 'coord'),
         ('digijack.py', 'running', 'effect'),
         ('digijack.py', 'running', 'pawn'),
         ('remotejack.py', '_steer_beams', 'CONVERGE_MAX'),
         ('remotejack.py', '_steer_beams', 'CONVERGE_MIN'),
         ('rooting.py', 'cname', 'exports'),
         ('rooting.py', 'cname', 'imports'),
         ('rooting.py', 'opath', 'exports'),
         ('rooting.py', 'opath', 'imports'),
         ('skills.py', '_decomp', 'sp'),
         ('skills.py', '_decomp', 'speed'),
         ('skills.py', '_decomp', 'vh'),
         ('skills.py', 'already', 'ctrl'),
         ('skills.py', 'already', 'manager'),
         ('skills.py', 'at', 'cam'),
         ('skills.py', 'at', 'd'),
         ('upkinflate.py', 'inflate_chunk', 'lzo_decompress'),
         ('upkinflate.py', 'lzo_decompress', '_lzo'),
         ('wwise_bank_tool.py', 'table', 'b')}


def _is_known(line: str) -> bool:
    import re as _re
    # greedy up to the line number, because a Windows path has a colon in it after the drive
    m = _re.match(r"(.+):\d+: (\w+)\(\) reads undefined '([^']+)'", line)
    return bool(m) and (os.path.basename(m.group(1)), m.group(2), m.group(3)) in KNOWN


if __name__ == "__main__":
    # With no arguments this used to check nothing and print CHECK OK, which is worse than useless:
    # a NameError in skills.py went out because every patch was followed by the bare form
    # (_find_object_any, 2026-09-22). No arguments now means every runtime module.
    targets = sys.argv[1:]
    if not targets:
        from build_release import RUNTIME
        here = os.path.dirname(os.path.abspath(__file__))
        targets = [os.path.join(here, n) for n in RUNTIME if n.endswith(".py")]
        print(f"checking all {len(targets)} runtime modules")
    found: list[str] = []
    for target in targets:
        found += [l for l in undefined_names(target) if not _is_known(l)]
    for line in sorted(set(found)):
        print(line)
    print("CHECK FAILED" if found else "CHECK OK")
    sys.exit(1 if found else 0)
