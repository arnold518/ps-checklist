"""Render partial review batches consistently with the pinned local MathJax.

This successor driver configures the existing renderer in its own process. It
does not edit the frozen legacy renderer or change any candidate math. Every
stage cache includes this driver's digest and the explicit engine choice.
"""
from argparse import ArgumentParser
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from corpus.batches import problem_corpus_review as review
from corpus.batches import problem_corpus_review_render as svg_review
from corpus.problem_corpus_pipeline import sha


def render_with_mathjax(*args,**kwargs):
    # The legacy renderer selects its existing MathJax branch when a formula
    # needs SVG. Match every existing Math node for this explicit review mode.
    # No artificial TeX or AST nodes are inserted into source or preview text.
    namespace=svg_review.legacy_render_pdf.__globals__
    original=namespace['TEX_GRAPHICS']
    namespace['TEX_GRAPHICS']=re.compile(r'',re.S)
    try:return svg_review.render_pdf(*args,**kwargs)
    finally:namespace['TEX_GRAPHICS']=original


def render_batch(corpus,transcriptions,batch,output):
    original_render,original_environment=review.render_pdf,review.environment
    def configured_environment():
        return {**original_environment(),'explicit_review_math_engine':'pinned-local-MathJax',
                'explicit_math_driver_sha256':sha(Path(__file__))}
    review.render_pdf=render_with_mathjax;review.environment=configured_environment
    try:return review.render_batch(corpus,transcriptions,batch,output)
    finally:review.render_pdf=original_render;review.environment=original_environment


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    for name in ('transcriptions','batch','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();render_batch(args.corpus,args.transcriptions,args.batch,args.output)

if __name__=='__main__':main()
