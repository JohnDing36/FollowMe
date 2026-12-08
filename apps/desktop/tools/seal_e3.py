import ast
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
OUT = BASE / 'deliverables/FollowMe-MVP-E3-20261121'
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
def put(name, value):
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    e2 = BASE/'deliverables/FollowMe-Excel-Demo-E2-20261120'
    for line in (e2/'SHA256SUMS.txt').read_text().splitlines():
        assert sha((e2/line[66:]).read_bytes()) == line[:64]
    baseline = BASE/'deliverables/FollowMe-Phase2B1-review-20261115-000145/FollowMe-Phase2B1-c9997dd.zip'
    with ZipFile(baseline) as archive:
        names=[n for n in archive.namelist() if not n.endswith('/')]
        assert all((ROOT/'vendor/baseline'/n).read_bytes()==archive.read(n) for n in names)
    put('Baseline-Proof.json',dict(commit='c9997ddab25fa3068050961ec2a3ba0f49af90c9',archive_sha256=sha(baseline.read_bytes()),vendor_members_verified=len(names),E2_sealed_artifacts_unchanged=True))
    live=json.loads((ROOT/'evidence/e3-live/result.json').read_text(encoding='utf-8'))
    assert live['completed'] and len(live['checks'])==12 and all(c['passed'] for c in live['checks'])
    put('Real-Excel-Check.json',live)
    suite=ET.parse(ROOT/'evidence/e3-final.xml').getroot().find('testsuite')
    stats={k:int(suite.attrib[k]) for k in ('tests','failures','errors','skipped')}
    assert stats==dict(tests=177,failures=0,errors=0,skipped=0)
    (OUT/'e3-final.xml').write_bytes((ROOT/'evidence/e3-final.xml').read_bytes())
    put('E3-Evidence.json',dict(date='2026-11-21',pytest=stats,seconds=float(suite.attrib['time']),author_execution_only=True,independent_execution_count=0,
        real_excel_checks=12,real_model_calls=0,cloud_activated=False,credential_created=False,new_dependencies_installed=False,
        status='LOCAL_TASK_WIRING_SLICE_PENDING_REVIEW',visual_overlay=False,dynamic_AI_guidance=False,
        mid_collection_cancel=False,source_qualification='controlled_unverified',production_READY=False))
    paths=[]
    for folder in ('src','tests','tools','vendor'):
        paths += [p for p in (ROOT/folder).rglob('*') if p.is_file() and p.suffix in ('.py','.md','.mjs','.toml') and '__pycache__' not in p.parts and 'node_modules' not in p.parts]
    paths += [p for p in ROOT.iterdir() if p.is_file() and (p.suffix in ('.cmd','.md','.toml','.lock') or p.name in ('.gitignore','.env.example'))]
    paths += [ROOT/'outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx']
    records=[]
    with ZipFile(OUT/'E3-Source-Snapshot.zip','w',ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            raw=path.read_bytes()
            if path.suffix=='.py': ast.parse(raw.decode('utf-8-sig'),filename=str(path))
            name=path.relative_to(ROOT).as_posix()
            records.append(dict(path=name,bytes=len(raw),sha256=sha(raw)))
            archive.writestr(name,raw)
    put('Source-Inventory.json',dict(root=str(ROOT),files=records,excluded=['.venv','.followme-local','real credentials','runtime workbook copies']))
    with ZipFile(OUT/'E3-Source-Snapshot.zip') as archive:
        assert all(sha(archive.read(r['path']))==r['sha256'] for r in records)
    selected=[OUT/'E3-Report.md',OUT/'MaaS-Preparation-State.md',ROOT/'E3-LOCAL-GUIDE.md']
    selected += sorted((ROOT/'src/followme_local').glob('*.py'))
    selected += [ROOT/n for n in ('src/followme_ui/local_setup.py','src/followme_ui/application/task_client.py','src/followme_ui/application/port.py',
        'src/followme_ui/application/dto.py','src/followme_ui/excel_demo/process_reader.py','src/followme_ui/excel_demo/protocol.py',
        'tools/local_authority_worker.py','tools/local_excel_connector.py','tools/check_e3_live.py','Start-Local-Task.cmd')]
    selected += [ROOT/'vendor/baseline/FollowMe/src/followme'/n for n in ('__init__.py','contracts.py','task_coordinator.py','excel_mapper.py','cell_reader.py','models.py')]
    selected += [ROOT/'tests'/n for n in ('test_local_authority.py','test_local_client.py','test_local_setup_gui.py','test_local_wire.py','test_model_port.py','test_import_boundaries.py')]
    selected += [OUT/'E3-Evidence.json',OUT/'Real-Excel-Check.json',OUT/'Baseline-Proof.json']
    packet=[f'FollowMe MVP E3 static review inputs\nDate: 2026-11-21 Asia/Shanghai\nSections: {len(selected)}\nRaw SHA refers to original bytes, not numbered decoded UTF-8 body. Author tests are not independent execution.\n\n']
    sections=[]
    for index,path in enumerate(selected,1):
        raw=path.read_bytes(); lines=raw.decode('utf-8-sig').splitlines(); sid=f'R{index:03d}'
        packet.append(f'===== BEGIN {sid} =====\nPath: {path}\nRaw bytes: {len(raw)}\nSHA-256: {sha(raw)}\nOriginal lines: {len(lines)}\n')
        packet.extend(f'{n:05d} | {line}\n' for n,line in enumerate(lines,1))
        packet.append(f'===== END {sid} =====\n\n')
        sections.append(dict(id=sid,path=str(path),sha256=sha(raw),lines=len(lines)))
    packet.append('END OF REVIEW INPUTS\n'); raw=''.join(packet).encode('utf-8')
    (OUT/'DeepSeek-E3-Review-Inputs.txt').write_bytes(raw)
    put('Review-Materials.json',dict(sections=sections,bytes=len(raw),lines=len(raw.splitlines()),sha256=sha(raw),
        exclusions=['unchanged full E2 UI source/test suite','Qt third-party implementation','real cloud configuration','runtime workbook copies']))
    sums=[sha(p.read_bytes())+'  '+p.name+'\n' for p in sorted(OUT.iterdir()) if p.is_file() and p.name!='SHA256SUMS.txt']
    (OUT/'SHA256SUMS.txt').write_text(''.join(sums),encoding='utf-8')
    print(json.dumps(dict(tests=stats,sections=len(selected),bytes=len(raw),sha256=sha(raw),source_members=len(records))))
if __name__=='__main__':
    raise SystemExit('Historical E3 packager disabled in E4; never overwrite sealed E3.')
