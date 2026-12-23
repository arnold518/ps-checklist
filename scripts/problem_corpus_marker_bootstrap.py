"""Normalize absent child collections without removing source pages or images.

Marker's heading processor and metadata exporter both iterate page children.
An absent collection with no structure becomes an empty list in the transient
layout model. Source PDF bytes and every page/image object remain intact.
Installed packages are never edited.
"""
from contextlib import contextmanager
from pathlib import Path
import hashlib,importlib.metadata,inspect,json,os,runpy,sys,tempfile


@contextmanager
def heading_guard(processor_class,record):
    original=processor_class.__call__
    def guarded(processor,document):
        before=tuple(document.pages)
        empty=[page for page in before if page.children is None]
        if any(getattr(page,'structure',None) for page in empty):
            raise ValueError('An absent child collection still has structure references.')
        missing=[page.page_id for page in empty]
        for page in empty:page.children=[]
        try:
            return original(processor,document)
        finally:
            preserved=len(document.pages)==len(before) and all(a is b for a,b in zip(before,document.pages))
            record({'total_pages':len(before),'original_page_ids':[page.page_id for page in before],
                    'pages_without_children':missing,'absent_child_collections_normalized':missing,
                    'original_page_objects_preserved':preserved})
            if not preserved:raise ValueError('The heading guard changed the original document pages.')
    processor_class.__call__=guarded
    try:yield
    finally:processor_class.__call__=original


def atomic_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as file:
        temporary=Path(file.name);json.dump(value,file,ensure_ascii=False,indent=4);file.write('\n')
    os.replace(temporary,path)


def main():
    marker=Path(sys.argv[1]).absolute();arguments=sys.argv[2:]
    if importlib.metadata.version('marker-pdf')!='2.2.1':raise ValueError('The heading guard needs its pinned Marker version.')
    from marker.processors.sectionheader import SectionHeaderProcessor
    module=Path(inspect.getfile(SectionHeaderProcessor))
    if hashlib.sha256(module.read_bytes()).hexdigest()!=os.environ['PS_CORPUS_SECTIONHEADER_SHA256']:
        raise ValueError('The installed heading processor differs from the reviewed profile.')
    output=Path(arguments[arguments.index('--output_dir')+1])
    def record(value):
        atomic_json(output/'header-guard-audit.json',{**value,'source_PDF_pages_removed':False,
            'installed_package_files_modified':False,'bootstrap_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    sys.argv=[str(marker),*arguments]
    with heading_guard(SectionHeaderProcessor,record):
        runpy.run_path(str(marker),run_name='__main__')


if __name__=='__main__':main()
