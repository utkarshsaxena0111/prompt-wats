"""Start the actual local ASGI server and smoke-test HTTP contracts (no deployment)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    root=Path(__file__).resolve().parents[1]
    command=[sys.executable,'-m','uvicorn','medsupply.api:app','--no-proxy-headers','--host','127.0.0.1','--port',str(port)]
    evidence={'command':command,'checks':[],'errors':[],'frontend_dist_exists':(root/'web/dist/index.html').is_file()}
    with tempfile.TemporaryFile(mode='w+') as server_log:
        server=subprocess.Popen(command,cwd=root,stdout=server_log,stderr=subprocess.STDOUT,
            env={**os.environ,'PYTHONPATH':str(root/'src'),'MEDSUPPLY_RATE_LIMIT':'100000','PYTHONDONTWRITEBYTECODE':'1'})
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=40,trust_env=False) as client:
                for _ in range(100):
                    if server.poll() is not None: raise RuntimeError('server terminated during startup')
                    try:
                        if client.get('/health',timeout=.25).status_code==200: break
                    except httpx.HTTPError: pass
                    time.sleep(.05)
                else: raise RuntimeError('server startup not observed')
                def check(method,path,status,body=None):
                    response=client.request(method,path,**({'json':body} if body is not None else {}))
                    evidence['checks'].append({'method':method,'path':path,'expected':status,'observed':response.status_code})
                    assert response.status_code==status,(path,response.status_code,response.text[:500])
                    return response
                health=check('GET','/health',200)
                assert health.json()['status']=='ok' and health.headers['x-content-type-options']=='nosniff'
                check('GET','/openapi.json',200)
                created=check('POST','/api/scenarios',200,{'seed':7,'facilities':2,'medicines':2,'horizon':7}).json()
                sid=created['scenario_id']; path=f'/api/scenarios/{sid}'
                assert created['revision']==0 and created['planner_diagnostics']['selected_policy']
                assert check('GET',path,200).json()==created
                assert check('GET',path+'/detail',200).json()['future_demand_hidden']
                assert check('POST',path+'/assistant',200,{'question':'stockout risk'}).json()['evidence']
                scenario=check('POST',path+'/what-if',200,{'demand_multiplier':1.5,'budget':0}).json()
                assert scenario['original_scenario_unchanged'] and scenario['source_revision']==0
                assert check('GET',path,200).json()==created
                check('POST',path+'/reject-transfer',409,{'shipment_id':'stale','revision':99})
                if created['plan']['transfers']:
                    transfer=created['plan']['transfers'][0]['shipment_id']
                    updated=check('POST',path+'/reject-transfer',200,{'shipment_id':transfer,'revision':0}).json()
                    assert updated['revision']==1
                else:
                    evidence['transfer_rejection']='No transfer in smoke seed; full regression tests exercise real transfer rejection.'
                check('POST','/api/scenarios',422,{'archetype':'invalid'})
                check('GET','/api/scenarios/missing',404)
                evidence['frontend_http']='Not tested: production dist absent' if not evidence['frontend_dist_exists'] else check('GET','/',200).status_code
        except Exception as exc:
            evidence['errors'].append(repr(exc))
        finally:
            server.terminate()
            try: server.wait(timeout=5)
            except subprocess.TimeoutExpired: server.kill();server.wait()
            server_log.seek(0)
            evidence['server_log']=server_log.read()
    args.output.write_text(json.dumps(evidence,indent=2)+'\n')
    print('HTTP checks:',len(evidence['checks']),'errors:',evidence['errors'])
    return int(bool(evidence['errors']))

if __name__=='__main__':
    raise SystemExit(main())
