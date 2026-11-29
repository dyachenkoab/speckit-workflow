#!/usr/bin/env python3
"""Run configured project checks; empty config is an error, not a pass."""
import json, sys, subprocess, shlex
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def main():
    c=json.loads((Path(__file__).with_name('config.json')).read_text())
    cmds=c['gate_commands']
    if not isinstance(cmds,list) or not cmds or any(not isinstance(x,list) or not x or any(not isinstance(v,str) or not v for v in x) for x in cmds):
        print('Configure nonempty gate_commands (array of argv arrays)',file=sys.stderr); return 2
    failed=False
    for cmd in cmds:
        print('\n$ '+shlex.join(cmd),flush=True)
        try: rc=subprocess.run(cmd,cwd=ROOT,stdin=subprocess.DEVNULL).returncode
        except OSError as e: print(e,flush=True); rc=127
        print(f'EXIT CODE: {rc}',flush=True); failed |= rc!=0
    return int(failed)
if __name__=='__main__': raise SystemExit(main())
