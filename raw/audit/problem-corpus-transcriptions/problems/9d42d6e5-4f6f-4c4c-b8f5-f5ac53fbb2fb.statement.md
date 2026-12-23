<section class="source-page" id="d2a-page-1" data-native-page="1">

<div class="source-header"><span>CEOI 2026</span><strong></strong><span>Day 2</span></div>

### Flower Cutting

<div class="source-limits"><em><span>Time limit: 4 s</span> <span>Memory limit: 256 MiB</span></em></div>

In the CEOI community garden, we are growing a collection of special flowers that tightly knit their roots together. If we cut them, they regrow, as long as we do not cut too aggressively and cause irreparable damage.

If a pair of flowers, $a$ and $b$, knit their roots together, we call them &quot;connected&quot;. Otherwise, they are &quot;disconnected&quot;. Roots grow according to the following rule: Let $a$ and $b$ be two disconnected flowers. If at least 2 other flowers $c$ and $d$ exist, such that each of $a$ and $b$ is connected with both $c$ and $d$, then roots between $a$ and $b$ will grow, and they will become connected.

These flowers have now been growing for a while, and all the roots that could grow by following the above rule have grown. In other words, if two flowers $a$ and $b$ are both connected with some flowers $c$ and $d$, then $a$ and $b$ are guaranteed to be connected with each other.

We need to uproot this garden and move it to the next CEOI location. To simplify the migration, we would like to cut as many roots as possible. However, we want the flowers to regrow back into their current state. What is the maximum number of connected pairs of flowers that we may cut so that they still regrow back into their current state? It does not matter how many iterations of growth it would take.

#### Input

The first line of the input contains two space-separated integers $n$ and $m$, the number of flowers and the number of existing connections between them. This is followed by $m$ lines, each containing a pair of integers $a_{i}$ and $b_{i}$, indicating that flowers $a_{i}$ and $b_{i}$ are connected. Flowers are marked with integers $1\,\mathit{.}\,\mathit{.}\,\mathit{.}\,n$. The input is guaranteed to follow the rule described in the task description.

##### Constraints

- $1\le n\le 1000$

- $1\le m\le 10^{5}$

##### Subtasks

- Subtask 1 (20 points): $n\le 10$ and $m\le 20$

- Subtask 2 (14 points): $m=\frac{n\mathbin{·}(n-1)}{2}$

- Subtask 3 (15 points): We guarantee that each flower is connected with at most 7 other flowers.

- Subtask 4 (15 points): $n\le 50$ and $m\le 1000$

- Subtask 5 (36 points): No additional constraints.

#### Output

Output a single integer — the maximum number of connections that we may cut.


<div class="source-page-footer">Page 3 of 8</div>

</section>

<section class="source-page" id="d2a-page-2" data-native-page="2">

<div class="source-header"><span>CEOI 2026</span><strong>Flower Cutting</strong><span>Day 2</span></div>

#### Example

<table class="source-sample"><colgroup><col style="width:52.63%"><col></colgroup><tbody><tr><th>Input</th><th>Output</th></tr><tr><td><pre><code>9 14&#10;1 2&#10;1 4&#10;1 5&#10;2 4&#10;2 5&#10;3 4&#10;4 5&#10;3 6&#10;4 6&#10;6 7&#10;6 9&#10;7 9&#10;8 9&#10;5 8</code></pre></td><td><pre><code>2</code></pre></td></tr></tbody></table>

##### Comment

The flowers in the example before any cutting. One can check that no additional connections can form based on the described growth procedure.

<img src="../assets/19b3647dfa935a849e3ddc7852609abf6d61db642b7b52876469e45c73ca9671.png" width="250.43481" style="height:auto;display:block;margin:auto" alt="Complete original flower-root graph before cutting, including all numbered vertices, black edges and red marked roots">

The flowers in the example after the cutting have 2 connections less. The connection between 1 and 2 can regrow because flowers 1 and 2 are both connected to flowers 4 and 5. Similarly, the connection between 4 and 5 can regrow because flowers 4 and 5 are both connected to flowers 1 and 2.

<img src="../assets/00a23a9a5744c84a0b7eb7b2de9eb99d3ac04fe4210550a5bc7544cd06520bdd.png" width="250.43481" style="height:auto;display:block;margin:auto" alt="Complete original flower-root graph after cutting, including all numbered vertices, edges and original color distinctions">


<div class="source-page-footer">Page 4 of 8</div>

</section>
