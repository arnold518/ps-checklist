// Run with: node tests/app/test_markdown.mjs
import assert from 'node:assert/strict';
import {parseBlocks, parseInline} from '../../src/markdown.js';

assert.deepEqual(parseBlocks('# Idea\r\nTwo\nlines\n\n- a\n- b\n1. c\n> q\n```cpp\n# not a heading\n\nint x;\n```\nend'), [
    {type: 'heading', level: 1, text: 'Idea'}, {type: 'paragraph', text: 'Two\nlines'},
    {type: 'list', ordered: false, items: ['a', 'b']}, {type: 'list', ordered: true, items: ['c']},
    {type: 'quote', text: 'q'}, {type: 'code', text: '# not a heading\n\nint x;'}, {type: 'paragraph', text: 'end'}]);
// Unfinished or unusual input must end, and keep its text.
for (const text of ['```\nopen', '#', '-', '#hash', '1.', '>', '```', '- ', '* * *', '   ']) {
    const shown = JSON.stringify(parseBlocks(text));
    for (const word of ['open', 'hash']) if (text.includes(word)) assert.ok(shown.includes(word));
}
assert.deepEqual(parseInline('**O(n)** `a*b` *fast* [cf](https://codeforces.com/) x'), [
    {type: 'strong', text: 'O(n)'}, {type: 'text', text: ' '}, {type: 'code', text: 'a*b'}, {type: 'text', text: ' '},
    {type: 'em', text: 'fast'}, {type: 'text', text: ' '},
    {type: 'link', text: 'cf', url: 'https://codeforces.com/'}, {type: 'text', text: ' x'}]);
// Products and formulas are not emphasis, and only web links become links.
for (const text of ['a*b*c', '2 * 3 * 4', '$a *b* c$', '[x](javascript:alert(1))', '<img src=x onerror=alert(1)>']) {
    assert.deepEqual(parseInline(text), [{type: 'text', text}]);
}
console.log('Markdown: blocks, inline text, formulas and unsafe links passed.');
