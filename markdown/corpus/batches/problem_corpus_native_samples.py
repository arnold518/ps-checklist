"""Recover literal samples from the explicit NEERC2013/2014 PDF table profile.

Glyph positions recover leading/repeated spaces and internal blank lines. Native
headings distinguish paired and stacked wide examples. No OCR, gold text or
readiness decisions are used by extraction.
"""
from argparse import ArgumentParser
from pathlib import Path
import json
import re
import sys
import unicodedata

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import fitz
from corpus import hand_checked
from corpus.export_problem_corpus import read_json
from corpus.problem_corpus_pipeline import save,sha

PROFILE={'name':'NEERC2013-2014-native-sample-grid-v1','font':'CMTT10',
         'font_size':10.909,'character_width_factor':.525,'line_pitch':13.55,
         'left_padding':5.98,'first_baseline_offset':9.68}


def nfkc(value):return unicodedata.normalize('NFKC',value)


def clustered(values,tolerance=.1):
    result=[]
    for value in sorted(values):
        if not result or value-result[-1]>tolerance:result.append(value)
    return result


def read_cell(page,coordinates,profile=PROFILE):
    left,top,right,bottom=coordinates;characters=[]
    for block in page.get_text('rawdict',clip=fitz.Rect(left+.35,top+.35,right-.35,bottom-.35))['blocks']:
        for line in block.get('lines',[]):
            for span in line['spans']:
                if span['font']!=profile['font'] or abs(span['size']-profile['font_size'])>.02:
                    raise ValueError('A sample uses an unreviewed native font or size.')
                for char in span['chars']:
                    value=char['c'];x,y=char['origin']
                    # Preserve actual literal symbols. A TeX font's Unicode
                    # metadata is not normalized or spell-corrected here.
                    if len(value)!=1 or not 32<=ord(value)<=126:
                        raise ValueError('A sample glyph needs an explicit Unicode mapping.')
                    dx=span['size']*profile['character_width_factor']
                    column=round((x-left-profile['left_padding'])/dx)
                    row=round((y-top-profile['first_baseline_offset'])/profile['line_pitch'])
                    if (column<0 or row<0 or abs(x-left-profile['left_padding']-column*dx)>dx*.18
                            or abs(y-top-profile['first_baseline_offset']-row*profile['line_pitch'])>.2):
                        raise ValueError('A sample glyph is outside the reviewed character/line grid: '+
                            repr({'glyph':value,'origin':[x,y],'cell':coordinates,'row':row,'column':column,
                                  'x_residual':x-left-profile['left_padding']-column*dx,
                                  'y_residual':y-top-profile['first_baseline_offset']-row*profile['line_pitch']}))
                    characters.append({'row':row,'column':column,'character':value,'origin':[x,y]})
    if not characters:raise ValueError('A sample data cell is empty or lost all native glyphs.')
    cells={}
    for char in characters:
        position=(char['row'],char['column'])
        if position in cells and cells[position]!=char['character']:
            raise ValueError('Two different sample glyphs occupy one character cell.')
        cells[position]=char['character']
    lines=[]
    for row in range(max(r for r,c in cells)+1):
        width=max((c for r,c in cells if r==row),default=-1)+1
        lines.append(''.join(cells.get((row,column),' ') for column in range(width)).rstrip(' '))
    return '\n'.join(lines),{'box':coordinates,'rows':len(lines),'internal_blank_rows':[i+1 for i,l in enumerate(lines) if not l],
                             'leading_spaces':[len(l)-len(l.lstrip(' ')) for l in lines],
                             'glyphs':characters,'trailing_invisible_spaces_automatically_proven':False}


HEADERS=('ACM ICPC 2013–2014, Northeastern European Regional Contest',
         'ACM ICPC 2014–2015, Northeastern European Regional Contest')


def extract(document,index,*,headers=HEADERS):
    lines=nfkc(document[0].get_text()).splitlines()
    if (lines[0] not in headers
            or not lines[2].startswith('Problem '+index+'. ')
            or lines[3]!='Input file:' or lines[5]!='Output file:'):
        raise ValueError('The selected PDF does not match this native statement family/index.')
    labels=lines[4],lines[6];cases=[];regions=[];pending=None;mode=None
    for number,page in enumerate(document,1):
        horizontal=[];vertical=[]
        for drawing in page.get_drawings():
            for item in drawing['items']:
                if item[0]!='l':continue
                a,b=item[1:3]
                if abs(a.y-b.y)<.02 and abs(a.x-b.x)>450 and 65<a.y<790:horizontal.append(a.y)
                if abs(a.x-b.x)<.02 and abs(a.y-b.y)>5:vertical.append((a.x,min(a.y,b.y),max(a.y,b.y)))
        borders=clustered(horizontal)
        if not borders:continue
        for top,bottom in zip(borders,borders[1:]):
            if bottom-top<2:continue
            native_lines=[line for block in page.get_text('dict',clip=fitz.Rect(46,top+.35,544,bottom-.35))['blocks'] for line in block.get('lines',[])]
            text=lambda line:nfkc(''.join(s['text'] for s in line['spans'])).strip()
            if not native_lines:continue
            heads=[(side,line) for line in native_lines for side,label in enumerate(labels) if text(line)==label]
            columns=clustered(x for x,y0,y1 in vertical if y0<=(top+bottom)/2<=y1)
            if heads:
                if len(heads)==2 and {side for side,line in heads}=={0,1}:
                    if len(columns)!=3:raise ValueError('Paired sample headings need three native column borders.')
                    for side,line in heads:
                        if not columns[side]<line['bbox'][0]<columns[side+1]:
                            raise ValueError('Native input/output headings appear in the wrong columns.')
                    mode='paired'
                elif len(heads)==1:
                    if len(columns)!=2:raise ValueError('A wide sample heading needs two outer borders.')
                    mode=('wide',heads[0][0])
                else:raise ValueError('Ambiguous native input/output sample labels.')
                continue
            if mode=='paired':
                if len(columns)!=3:raise ValueError('A paired sample data row changed its native columns.')
                values=[];proof=[]
                for side in (0,1):
                    value,evidence=read_cell(page,[columns[side],top,columns[side+1],bottom]);values.append(value);proof.append(evidence)
                cases.append(values);regions.append({'page':number,'top':top,'bottom':bottom,'mode':'paired','cells':proof})
            elif isinstance(mode,tuple):
                if len(columns)!=2:raise ValueError('A stacked wide sample data row changed its borders.')
                value,evidence=read_cell(page,[columns[0],top,columns[1],bottom])
                if mode[1]==0:
                    if pending is not None:raise ValueError('A wide sample input has no matching output.')
                    pending=(value,{'page':number,'top':top,'bottom':bottom,'cell':evidence})
                else:
                    if pending is None:raise ValueError('A wide sample output has no matching input.')
                    cases.append([pending[0],value]);regions.append({'page':number,'mode':'wide-stacked','input':pending[1],
                        'output':{'page':number,'top':top,'bottom':bottom,'cell':evidence}});pending=None
            else:raise ValueError('A native sample body has no preceding input/output headings.')
    if not cases or pending is not None:raise ValueError('Native sample coverage is incomplete.')
    return {'native_header_lines':lines[:7],'sample_labels':list(labels),'sample_cases':cases,'sample_geometry':regions,
            'source_only_extraction':True,'reference_Markdown_used':False,'new_ready_roles':0}


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--inventory',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--corpus',type=Path,default=ROOT/'work/current');args=parser.parse_args()
    output=args.output.resolve();corpus=args.corpus.resolve()
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or hand_checked(output):
        raise ValueError('Use isolated sample evidence outside canonical/frozen corpus.')
    rows=[];exceptions=[]
    for target in read_json(args.inventory)['records']:
        pdf=corpus/target['statement_pdf']['path'];assert sha(pdf)==target['statement_pdf']['sha256']
        try:
            with fitz.open(pdf) as document:row=extract(document,target['index'])
        except ValueError as error:
            exceptions.append({'index':target['index'],'problem_id':target['problem_id'],'source_PDF_sha256':sha(pdf),'reason':str(error)})
            continue
        row.update(index=target['index'],problem_id=target['problem_id'],source_PDF_sha256=sha(pdf));rows.append(row)
    save(output/'source-samples.json',{'profile':PROFILE,'records':rows,'exceptions':exceptions,'new_ready_roles':0,'canonical_writes':0,
         'implementation_sha256':sha(Path(__file__)),'reference_Markdown_used':False})
    print('Extracted',len(rows),'native statement sample packs;',sum(len(r['sample_cases']) for r in rows),'cases;',len(exceptions),'explicit exceptions.')
    if exceptions:print(exceptions)

if __name__=='__main__':main()
