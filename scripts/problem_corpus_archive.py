"""Seal reusable staged corpus evidence into a hash-verified durable archive."""
from argparse import ArgumentParser
import gzip
import hashlib
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.export_problem_corpus import json_text,read_json,write_file
from scripts.problem_corpus_pipeline import sha
from scripts.problem_corpus_merge import verify_archive


def pack(source, destination):
    source,destination=Path(source).resolve(),Path(destination).resolve()
    if destination.is_relative_to(source):raise ValueError('Archive must be outside its source tree.')
    files=[p for p in sorted(source.rglob('*')) if p.is_file() and p.name!='.lock']
    if not files or any(p.is_symlink() for p in files):
        raise ValueError('A stage must contain regular retained files, not symlink targets.')
    payloads={str(p.relative_to(source)):sha(p) for p in files}
    receipt_path=destination.with_suffix('.receipt.json')
    if destination.exists() or receipt_path.exists():
        previous=read_json(receipt_path)
        if previous['payload_sha256']!=payloads:raise ValueError('Existing archive belongs to a different stage version.')
        verify_archive(destination,previous)
        return {**previous,'cached':True}
    with tempfile.NamedTemporaryFile(prefix='corpus-evidence-',suffix='.tar.gz',dir='/tmp') as temporary:
        with gzip.GzipFile(filename='',fileobj=temporary,mode='wb',mtime=0) as zipped:
            with tarfile.open(fileobj=zipped,mode='w|') as archive:
                for path in files:archive.add(path,arcname=str(path.relative_to(source)),recursive=False)
        temporary.flush();size=Path(temporary.name).stat().st_size
        destination.parent.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(destination.parent).free<size+64*1024**2:
            raise ValueError('Insufficient reserve for durable staging.')
        write_file(destination,Path(temporary.name).read_bytes())
    report=read_json(source/'report.json')
    receipt={'status':'staged-source-evidence-preserved-and-member-hashes-verified',
             'archive_path':str(destination.relative_to(ROOT)) if destination.is_relative_to(ROOT) else str(destination),
             'archive_sha256':sha(destination),'compressed_bytes':size,'payload_sha256':payloads,
             'restored_member_hashes_checked':len(payloads),'new_staged_editorial_PDFs':report['problem_PDFs_staged'],
             'new_globally_ready_sections':0,'model_calls':0,'full_goal_active':True,'full_goal_complete':False}
    verify_archive(destination,receipt)
    write_file(receipt_path,json_text(receipt).encode())
    return {**receipt,'cached':False}


def main():
    parser=ArgumentParser(description=__doc__);parser.add_argument('--stage',type=Path,required=True);parser.add_argument('--archive',type=Path,required=True)
    args=parser.parse_args();result=pack(args.stage,args.archive)
    print(json_text({k:v for k,v in result.items() if k!='payload_sha256'}))


if __name__=='__main__':main()
