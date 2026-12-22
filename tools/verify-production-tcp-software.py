"""Offline-only selected-TCP regression wrapper. Never starts a hardware Gateway."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--compiler-python',type=Path,help='Existing Python containing ziglang; no installs performed')
    args=p.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    commands=[
        ('gateway-m1-m2-regressions',[sys.executable,'-m','unittest','discover','-s','tests/gateway','-v']),
        ('aya-helper-regressions',[sys.executable,'-m','unittest','discover','-s','esp32_b_inspection/tools','-p','test_tools.py','-v']),
        ('zeina-firmware-regressions',[sys.executable,'tests/esp32_a/test_firmware.py','--executable',str(ROOT/'build/zeina/station.exe'),'--report',str(out/'zeina-results.json')]),
        ('aya-native-unit',[str(ROOT/'build/aya-native/unit.exe')]),
        ('cross-team-vectors',[str(ROOT/'build/aya-native/vectors.exe')]),
    ]
    if args.compiler_python:
        commands.append(('aya-m1-logic-compile',[str(args.compiler_python.resolve()),'-m','ziglang','c++','-std=c++17','-Iesp32_b_inspection/main','-c','esp32_b_inspection/tests/logic_compile_checks.cpp','-o',str(out/'logic-compile-checks.o')]))
    results=[]
    for name,command in commands:
        started=datetime.now(timezone.utc).isoformat()
        r=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180)
        (out/(name+'.log')).write_text(r.stdout+r.stderr,encoding='utf-8')
        results.append(dict(name=name,command=command,started_utc=started,exit_code=r.returncode,hardware_test=False))
        print(('PASS' if r.returncode==0 else 'FAIL'),name,flush=True)
    (out/'software-regressions.json').write_text(json.dumps(dict(selected_protocol='TCP',hardware_test=False,
        source_root=str(ROOT),results=results),indent=2),encoding='utf-8')
    return 0 if all(r['exit_code']==0 for r in results) else 1


if __name__=='__main__':
    sys.exit(main())
