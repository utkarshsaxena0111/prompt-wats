"""Expanded matrix checks against the exact archive and deterministic/timeout solves."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

from verify_optimizer_equivalence import EXPECTED, ARCHETYPES, cases, load_package, run_case


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assert hashlib.sha256(args.archive.read_bytes()).hexdigest() == EXPECTED
    work = [(dict(seed=200+i, facilities=4+i%2, medicines=3, horizon=21+7*(i%2),
                   archetype=ARCHETYPES[i%9], budget=100000, banned=i%2==0), 'matrix')
            for i in range(8)]
    work.extend(({**c, 'time_limit': .001 if i >= 2 else 2.0}, 'solve')
                for i,c in enumerate(list(cases())[12:16]))
    report = {'cases': [], 'errors': []}
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(args.archive) as archive:
            archive.extractall(tmp)
        old = load_package('large_reference', Path(tmp)/'prompt-wats-main/src/medsupply')
        new = load_package('large_candidate', Path(__file__).resolve().parents[1]/'src/medsupply')
        for case, mode in work:
            try:
                row = run_case(old, new, case, mode)
                report['cases'].append(row)
                print(mode, case['seed'], 'matrix equal', row.get('limitation',''), flush=True)
            except Exception as error:
                report['errors'].append({'case':case,'mode':mode,'error':repr(error)})
                print(mode, case['seed'], repr(error), flush=True)
            args.output.write_text(json.dumps(report, indent=2, default=str)+'\n')
    return int(bool(report['errors']))


if __name__ == '__main__':
    raise SystemExit(main())
