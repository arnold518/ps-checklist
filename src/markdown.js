// The small part of Markdown that notes use. It produces data, never HTML, so a
// note cannot inject markup into the page.
const INLINE = /(\$[^$\n]+\$)|`([^`\n]+)`|\*\*([^\n]+?)\*\*|(?<![\w*])\*([^\s*][^*\n]*)\*(?!\w)|\[([^\]\n]+)\]\((https?:\/\/[^\s()]+)\)/g;
const START = /^(#{1,6}\s|\s*[-*]\s|\s*\d+[.)]\s|>|```)/;

export function parseInline(text) {
    const parts = [];
    let end = 0;
    const plain = value => { if (value) parts.push({type: 'text', text: value}); };
    for (const match of text.matchAll(INLINE)) {
        const [whole, math, code, strong, emphasis, label, url] = match;
        plain(text.slice(end, match.index));
        end = match.index + whole.length;
        if (math) plain(math);
        else if (code) parts.push({type: 'code', text: code});
        else if (strong) parts.push({type: 'strong', text: strong});
        else if (emphasis) parts.push({type: 'em', text: emphasis});
        else parts.push({type: 'link', text: label, url});
    }
    plain(text.slice(end));
    return parts;
}

export function parseBlocks(text) {
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    const blocks = [];
    for (let i = 0; i < lines.length;) {
        const line = lines[i];
        if (!line.trim()) { i++; continue; }
        if (line.startsWith('```')) {
            const code = [];
            for (i++; i < lines.length && !lines[i].startsWith('```'); i++) code.push(lines[i]);
            i++;
            blocks.push({type: 'code', text: code.join('\n')});
            continue;
        }
        const heading = line.match(/^(#{1,6})\s+(.*)$/);
        if (heading) {
            blocks.push({type: 'heading', level: heading[1].length, text: heading[2]});
            i++;
            continue;
        }
        const item = /^\s*(?:[-*]|(\d+)[.)])\s+(.*)$/;
        const first = line.match(item);
        if (first) {
            const list = {type: 'list', ordered: first[1] !== undefined, items: []};
            for (let match; i < lines.length && (match = lines[i].match(item))
                    && (match[1] !== undefined) === list.ordered; i++) list.items.push(match[2]);
            blocks.push(list);
            continue;
        }
        if (line.startsWith('>')) {
            const quote = [];
            for (; i < lines.length && lines[i].startsWith('>'); i++) quote.push(lines[i].replace(/^>\s?/, ''));
            blocks.push({type: 'quote', text: quote.join('\n')});
            continue;
        }
        const paragraph = [line];
        for (i++; i < lines.length && lines[i].trim() && !START.test(lines[i]); i++) paragraph.push(lines[i]);
        blocks.push({type: 'paragraph', text: paragraph.join('\n')});
    }
    return blocks;
}
