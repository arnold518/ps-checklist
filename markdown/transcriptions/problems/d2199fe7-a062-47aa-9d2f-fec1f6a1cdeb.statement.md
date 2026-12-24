<section class="source-page" id="ancient-page-1" data-native-page="1">

<div class="source-publication-header source-word-header"><div class="source-publication-left"><strong>BOI 2005</strong><br><br><strong>Pasvalys<br>Lithuania</strong></div><img src="../assets/687e7cc10b85a526fc523a164a90c6b32f27ab0071134c4222d5c461aaec51b6.jpeg" alt="BOI 2005 Pasvalys event logo" width="89.9200" style="height:auto;"><div class="source-publication-right"><strong>Day 2<br><em>Ancient Manuscript</em></strong><br>Language: <strong>ENG</strong></div></div>

### Ancient Manuscript (Latvia)

#### TASK

Baltic archaeologists are currently engaged in a very important project and have recently found an ancient manuscript that seems to be crucial for the understanding of the culture that inhabited the area they are exploring. The manuscript is full of drawings, so scientists are able to get a general feel for the subject of the document.

However, there is also a written part, and with that scientists are in trouble. Apart from the language used in the writing being a very ancient, several parts of manuscript were destroyed, some letters disappeared, and they are unable to completely understand what is written there.

One of the scientists said, that the words in the manuscript remind him of a language about which it is known that in any word there may be no more than $\mathrm{V}_{\mathrm{C}}$ and $\mathrm{C}_{\mathrm{C}}$ consecutive vowels and consonants, respectively, and that no more than $\mathrm{V}_{\mathrm{E}}$ and $\mathrm{C}_{\mathrm{E}}$ consecutive vowels and consonants, respectively, may be equal.

That scientist left the group in search of a more precise information. The others, while waiting for that scientist to return, decided to check whether nothing in the manuscript contradicts his hypothesis and estimate the amount of work that may lie ahead, so they want to know in how many different ways the manuscript can possibly be deciphered. We must help them!

Note: vowels are “aeiou” and there are 21 other letters in the alphabet – consonants.

#### INPUT

The input file name is `ANCIENT.IN` The first line of the input file contains four integers $\mathrm{V}_{\mathrm{E}}$, $\mathrm{V}_{\mathrm{C}}$, $\mathrm{C}_{\mathrm{E}}$ and $\mathrm{C}_{\mathrm{C}}$ ($1 \le \mathrm{V}_{\mathrm{E}} \le \mathrm{V}_{\mathrm{C}} \le 4$, $1 \le \mathrm{C}_{\mathrm{E}} \le \mathrm{C}_{\mathrm{C}} \le 4$) separated by single spaces. The second line contains one word extracted from the manuscript consisting of up to 15 Latin alphabet lowercase letters with missing characters (if any) designated by “\*”.

#### OUTPUT

The output file name is `ANCIENT.OUT`. One integer, describing in how many ways it is possible to make up a legal word based only on the constraints given. You may assume that the answer will fit into a 64-bit signed integer. It may happen that scientist’s conjecture about the language is incorrect and that there are no ways to make up a legal word; in this case, the answer is, obviously, 0


<div class="source-page-footer source-word-footer"><span>7.5.2005</span><span>Page 1 of 2</span><strong><code>ANCIENT</code></strong></div>

</section>

<section class="source-page" id="ancient-page-2" data-native-page="2">

<div class="source-publication-header source-word-header"><div class="source-publication-left"><strong>BOI 2005</strong><br><br><strong>Pasvalys<br>Lithuania</strong></div><img src="../assets/687e7cc10b85a526fc523a164a90c6b32f27ab0071134c4222d5c461aaec51b6.jpeg" alt="BOI 2005 Pasvalys event logo" width="89.9200" style="height:auto;"><div class="source-publication-right"><strong>Day 2<br><em>Ancient Manuscript</em></strong><br>Language: <strong>ENG</strong></div></div>

#### EXAMPLES

<table class="source-sample source-plain-sample"><thead><tr><th><code>INPUT</code></th><th><code>OUTPUT</code></th></tr></thead><tbody><tr><td><pre>1 1 1 1 
a** </pre></td><td><pre>105 </pre></td></tr><tr><td><pre>1 1 1 1 
b*i </pre></td><td><pre>0 </pre></td></tr><tr><td><pre>1 2 1 2 
ancient </pre></td><td><pre>1 </pre></td></tr><tr><td><pre>4 4 4 4 
man****ipt </pre></td><td><pre>261870 </pre></td></tr><tr><td><pre>2 2 2 2 
*boi* </pre></td><td><pre>546 </pre></td></tr></tbody></table>


<div class="source-page-footer source-word-footer"><span>7.5.2005</span><span>Page 2 of 2</span><strong><code>ANCIENT</code></strong></div>

</section>
