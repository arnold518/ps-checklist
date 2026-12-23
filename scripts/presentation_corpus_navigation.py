"""Preserve explicitly reviewed Beamer links and inert pdfpages helper widgets."""
import math
import re

import fitz

NAMED_ACTIONS = {'GoToPage', 'GoBack', 'GoForward', 'Find'}
LINK_KEYS = {'Type', 'Subtype', 'Rect', 'A', 'Border', 'BS', 'C', 'H', 'F'}
WIDGET_KEYS = {'Type', 'Subtype', 'Rect', 'FT', 'Ff', 'T'}


def annotation_xrefs(page):
    kind, value = page.parent.xref_get_key(page.xref, 'Annots')
    if kind == 'null':
        return []
    if kind != 'array' or not re.fullmatch(r'\[\s*(?:\d+\s+0\s+R\s*)*\]', value):
        raise ValueError('Presentation annotations need a reviewed array of indirect objects.')
    refs = [int(value) for value in re.findall(r'(\d+)\s+0\s+R', value)]
    if len(refs) != len(set(refs)):
        raise ValueError('Presentation annotations contain duplicate references.')
    return refs


def rectangle(document, xref, page):
    kind, value = document.xref_get_key(xref, 'Rect')
    if kind != 'array':
        raise ValueError('Presentation annotation lacks a rectangle.')
    values = re.findall(r'-?(?:\d+(?:\.\d*)?|\.\d+)', value)
    if len(values) != 4:
        raise ValueError('Presentation annotation rectangle is invalid.')
    points = list(map(float, values))
    if not all(math.isfinite(value) for value in points):
        raise ValueError('Presentation annotation rectangle is not finite.')
    box = fitz.Rect(points) * page.transformation_matrix
    if box.is_empty or not page.rect.contains(box):
        raise ValueError('Presentation annotation is outside its page.')
    return list(box)


def presentation_state(page):
    document = page.parent
    if page.rotation or document.xref_get_key(document.pdf_catalog(), 'AcroForm')[0] != 'null':
        raise ValueError('Presentation rotation or interactive form needs separate review.')
    if any(document.xref_get_key(page.xref, key)[0] != 'null' for key in ('AA', 'Dur')):
        raise ValueError('Presentation page actions or durations need separate review.')
    kind, value = document.xref_get_key(page.xref, 'Trans')
    if kind == 'null':
        transition = None
    elif kind == 'dict' and re.sub(r'\s+', '', value) == '<</S/R>>':
        transition = '<</S/R>>'
    else:
        raise ValueError('Presentation transition needs separate review.')
    widgets = []
    for xref in annotation_xrefs(page):
        subtype = document.xref_get_key(xref, 'Subtype')[1]
        if subtype == '/Link':
            continue
        if (subtype != '/Widget' or set(document.xref_get_keys(xref)) != WIDGET_KEYS
                or document.xref_get_key(xref, 'Type') != ('name', '/Annot')
                or document.xref_get_key(xref, 'FT') != ('name', '/Btn')
                or document.xref_get_key(xref, 'Ff') != ('int', '65537')):
            raise ValueError('Presentation contains an unreviewed annotation or widget.')
        kind, name = document.xref_get_key(xref, 'T')
        if kind != 'string' or not re.fullmatch(r'pbs@ARFix@[1-9]\d*', name):
            raise ValueError('Presentation widget is not a named inert pdfpages helper.')
        fields = {key: document.xref_get_key(xref, key)[1] for key in WIDGET_KEYS}
        fields['T'] = fitz.get_pdf_str(name)
        canonical = '<< ' + ' '.join('/' + key + ' ' + fields[key] for key in sorted(fields)) + ' >>'
        widgets.append({'name': name, 'box': rectangle(document, xref, page), 'raw_object': canonical})
    return {'transition': transition, 'widgets': widgets}


def page_navigation(page, *, offset=0, appearance=False):
    # Parse native objects: get_links omits /Named viewer actions and then loses
    # the xrefs of the remaining links on these mixed annotation pages.
    from scripts.packet_corpus_equivalence import internal_destination, link_appearance

    presentation_state(page)
    document = page.parent
    names, pages = None, None
    records = []
    for xref in annotation_xrefs(page):
        if document.xref_get_key(xref, 'Subtype')[1] != '/Link':
            continue
        keys = set(document.xref_get_keys(xref))
        if (not {'Type', 'Subtype', 'Rect', 'A'} <= keys or not keys <= LINK_KEYS
                or document.xref_get_key(xref, 'Type') != ('name', '/Annot')):
            raise ValueError('Presentation link has unreviewed properties.')
        backend = fitz.mupdf
        pdf = fitz._as_pdf_document(document)
        annotation = backend.pdf_load_object(pdf, xref)
        action = backend.pdf_dict_gets(annotation, 'A')
        if not backend.pdf_is_dict(action) or backend.pdf_dict_len(action) != 2:
            raise ValueError('Presentation link has an unsupported or chained action.')
        action_kind = document.xref_get_key(xref, 'A/S')
        if action_kind == ('name', '/Named'):
            kind, name = document.xref_get_key(xref, 'A/N')
            if kind != 'name' or name[1:] not in NAMED_ACTIONS:
                raise ValueError('Presentation viewer action requires separate review.')
            target = {'type': 'named-action', 'name': name[1:]}
        elif action_kind == ('name', '/GoTo'):
            kind, value = document.xref_get_key(xref, 'A/D')
            if kind in ('string', 'name'):
                if names is None:
                    names = document.resolve_names()
                name = value[1:] if kind == 'name' else value
                resolved = names.get(name, {})
                number = resolved.get('page', -1)
            elif kind == 'array':
                match = re.match(r'\[\s*(\d+)\s+0\s+R\b', value)
                if not match:
                    raise ValueError('Presentation destination needs a resolved page reference.')
                if pages is None:
                    pages = {document.page_xref(i): i for i in range(len(document))}
                number = pages.get(int(match[1]), -1)
            else:
                raise ValueError('Presentation destination is unsupported.')
            number, point, zoom = internal_destination(page, {'xref': xref, 'page': number})
            target = {'type': 'internal', 'page': number + offset, 'point': point, 'zoom': zoom}
        else:
            raise ValueError('Presentation link action requires separate review.')
        record = {'box': rectangle(document, xref, page), 'target': target}
        if appearance:
            record['appearance'] = link_appearance(page, {'xref': xref})
        # Native order matters for the small overlapping navigation buttons.
        records.append(record)
    return records


def append_annotation(document, page_number, raw_object):
    page = document[page_number]
    refs = annotation_xrefs(page)
    xref = document.get_new_xref()
    document.update_object(xref, raw_object)
    refs.append(xref)
    document.xref_set_key(page.xref, 'Annots', '[' + ' '.join(f'{ref} 0 R' for ref in refs) + ']')


def insert_navigation(document, navigation, *, offset=0):
    from scripts.packet_corpus_equivalence import LINK_APPEARANCE

    number_text = lambda value: format(value, '.10g')
    for index, links in enumerate(navigation):
        page_number = offset + index
        page = document[page_number]
        if annotation_xrefs(page):
            raise ValueError('Presentation navigation copy needs a clean annotation array.')
        for link in links:
            target = link['target']
            box = fitz.Rect(link['box']) * ~page.transformation_matrix
            raw = '<< /Type /Annot /Subtype /Link /Rect [' + ' '.join(map(number_text, box)) + '] '
            if target['type'] == 'internal':
                target_page = target['page'] + offset
                if not 0 <= target_page < len(document):
                    raise ValueError('Presentation link leaves the copied pages.')
                point = fitz.Point(target['point']) * ~document[target_page].transformation_matrix
                raw += f'/A << /S /GoTo /D [{document.page_xref(target_page)} 0 R /XYZ '
                raw += ' '.join(map(number_text, [point.x, point.y, target['zoom']])) + '] >> '
            elif target['type'] == 'named-action' and target['name'] in NAMED_ACTIONS:
                raw += '/A << /S /Named /N /' + target['name'] + ' >> '
            else:
                raise ValueError('Presentation copy has an unsupported link target.')
            raw += ' '.join('/' + key + ' ' + value for key, value in link['appearance'].items() if key in LINK_APPEARANCE)
            append_annotation(document, page_number, raw + ' >>')


def copy_presentation_state(document, source_page, target_page):
    state = presentation_state(source_page)
    existing = {widget['name'] for i, page in enumerate(document) if i != target_page
                for widget in presentation_state(page)['widgets']}
    for widget in state['widgets']:
        if widget['name'] in existing:
            raise ValueError('Presentation helper names collide across copied members.')
        append_annotation(document, target_page, widget['raw_object'])
        existing.add(widget['name'])
    if state['transition'] is not None:
        document.xref_set_key(document.page_xref(target_page), 'Trans', state['transition'])


def same_presentation_state(first, second):
    return presentation_state(first) == presentation_state(second)
