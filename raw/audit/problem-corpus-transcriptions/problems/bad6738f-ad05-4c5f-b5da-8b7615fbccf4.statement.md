<section class="source-page" id="watchmen-statement-native-page-1" data-native-page="1">

![BOI 2021 Lübeck logo](../assets/5aef23f00593b652e56c1723a603f24e7f814dbb65c330e7d1d147dbd51049e3.png)

**BOI 2021**  
Lübeck, Germany (online only)  
April 23–26, 2021  
**Day 1**  
Task: **watchmen**  
Language: **en**

### From Hacks to Snitches (watchmen)

As one can’t make a living from the prizes awarded at computer science competitions, you have decided to get into the art business—or, more precisely, into a certain museum you have chosen for your debut as an art thief. Unfortunately, this museum is guarded quite well: there are $K$ watchmen patrolling the building, each touring on his own simple closed path through the museum.

To coordinate your operation, you use a map of the area which describes the museum as a set of $M$ corridors connecting $N$ corners, numbered from 1 to $N$. You start at corner 1, whereas your target—a valuable exhibit—is located at corner $N$. Of course, one can reach any corner of the museum from any other corner, but you are not sure whether this is possible *without getting noticed*, that is, without ever being at the same corner as a watchman and without passing a watchman in a corridor.

Fortunately, you got your hands on the guard roster. So you know for each watchman where he is located at the beginning and which route he is taking. Each minute, a watchman moves from his current position to the next corner on his route, and you can either stay at your current position or move to an adjacent corner. You observed that *no two of the watchmen’s routes intersect* and that neither your starting position nor your target is contained in any of them.

Write a program that uses this information to either calculate the minimum amount of time in minutes you need to safely reach your target<sup><a href="#watchmen-statement-footnote-1">*</a></sup> without being noticed<sup><a href="#watchmen-statement-footnote-2">†</a></sup> or to decide that this is impossible.

#### Input

The first line of input contains the integers $N$ and $M$ described above. The following $M$ lines each contain two integers $u$ and $v$ ($1\le u,v\le N$, $u\ne v$), meaning that there is a corridor directly connecting corners $u$ and $v$. It is guaranteed that at most one corridor directly connects any two given corners.

The next line contains the single integer $K$ described above. Then $K$ lines follow; the $i$th of these lines contains a sequence of integers, describing the route of the $i$th watchman as follows: The first integer $\ell_i$ gives the number of distinct corners on the route. Then $\ell_i$ pairwise distinct integers $v_1,\ldots,v_{\ell_i}$ specify the sequence of corners the watchman passes on his route. More precisely, the watchman starts at corner $v_1$, in one minute he will be at $v_2$, and so on; after $\ell_i$ minutes he will be at $v_1$ again.

#### Output

Your program should output a single line. This should consist of an integer, the minimum amount of time in minutes you need to safely reach your target, or the string `impossible` if there is no way to achieve this.

#### Constraints

We always have $1\le N\le250\,000$, $1\le M\le3\,000\,000$, $3\le\ell_i\le1\,500$, and $\ell_1+\cdots+\ell_K\le2\,750$.

**Subtask 1 ($\mathbf{5}$ points).** $N,M\le100\,000$, $K=1$, $\ell_1\le125$

<div class="source-footnote" id="watchmen-statement-footnote-1">

\* Once you reach the exhibit, you will open a window and leave the museum by means of the fancy wingsuit you won in your national computer science competition, so there is no need to plan a safe route back.

</div>

<div class="source-footnote" id="watchmen-statement-footnote-2">

† *Of course*, you are a gentleman thief who would never lay a finger on the watchmen!

</div>

<p class="source-page-footer" align="center">1/3</p>

</section>

<section class="source-page" id="watchmen-statement-native-page-2" data-native-page="2">

![BOI 2021 Lübeck logo](../assets/5aef23f00593b652e56c1723a603f24e7f814dbb65c330e7d1d147dbd51049e3.png)

**BOI 2021**  
Lübeck, Germany (online only)  
April 23–26, 2021  
**Day 1**  
Task: **watchmen**  
Language: **en**

**Subtask 2 ($\mathbf{10}$ points).** $N,M\le100\,000$, $\ell_1+\cdots+\ell_K\le125$ and no corridor connects the routes of two distinct watchmen.

**Subtask 3 ($\mathbf{10}$ points).** $\ell_i\le200$, $\ell_1+\cdots+\ell_K\le350$ and no corridor connects the routes of two distinct watchmen.

**Subtask 4 ($\mathbf{10}$ points).** No corridor connects the routes of two distinct watchmen.

**Subtask 5 ($\mathbf{25}$ points).** $\ell_1+\cdots+\ell_K\le125$

**Subtask 6 ($\mathbf{20}$ points).** $\ell_i\le200$, $\ell_1+\cdots+\ell_K\le350$

**Subtask 7 ($\mathbf{20}$ points).** No further constraints.

#### Samples

<table class="source-sample" style="table-layout:fixed;width:70.241455%"><colgroup><col style="width:49.949088%"><col style="width:50.050912%"></colgroup><thead><tr><th style="font-weight:normal;white-space:nowrap">Input</th><th style="font-weight:normal;white-space:nowrap">Output</th></tr></thead><tbody><tr><td><pre>6 6
1 2
2 3
3 4
4 5
5 2
5 6
1
4 3 2 5 4</pre></td><td><pre>4</pre></td></tr><tr><td><pre>6 6
1 2
2 3
3 4
4 5
5 2
5 6
1
4 4 5 2 3</pre></td><td><pre>5</pre></td></tr></tbody></table>

<p class="source-page-footer" align="center">2/3</p>

</section>

<section class="source-page" id="watchmen-statement-native-page-3" data-native-page="3">

![BOI 2021 Lübeck logo](../assets/5aef23f00593b652e56c1723a603f24e7f814dbb65c330e7d1d147dbd51049e3.png)

**BOI 2021**  
Lübeck, Germany (online only)  
April 23–26, 2021  
**Day 1**  
Task: **watchmen**  
Language: **en**

<table class="source-sample" style="table-layout:fixed;width:70.139187%"><colgroup><col style="width:49.924653%"><col style="width:50.075347%"></colgroup><thead><tr><th style="font-weight:normal;white-space:nowrap">Input</th><th style="font-weight:normal;white-space:nowrap">Output</th></tr></thead><tbody><tr><td><pre>11 13
1 2
2 3
3 4
4 2
3 5
5 6
6 7
7 5
6 8
8 9
9 10
10 8
9 11
3
3 4 2 3
3 7 6 5
3 10 8 9</pre></td><td><pre>impossible</pre></td></tr></tbody></table>

The following picture corresponds to the situation of the first sample case above:

<figure class="source-figure" style="clear:both;margin:1em auto;width:179px"><img width="179" src="../assets/a2f593e9f69cb9d4b692953b4ffaf92f41d0039e6d0563b37478570db7a27f73.png" alt="Six museum corners joined by corridors 1–2, 2–3, 3–4, 4–5, 5–2 and 5–6; corner 3 is bold and shoe prints mark the watchman route 3–2–5–4–3"></figure>

Here, the corner where the watchman is located at the beginning is shown in bold and his route is indicated by shoe prints. An optimal route for you would be the following: you wait at your starting location (corner 1) for one minute, and then go to corners 2, 5, and finally 6 without further delay.

The second sample has the same museum layout, but the starting location and direction of the watchman differ. A possible optimal route: go from 1 to 2, 3, 4, 5, and finally 6.

#### Limits

Time: 4 s  
Memory: 512 MiB

<p class="source-page-footer" align="center">3/3</p>

</section>
