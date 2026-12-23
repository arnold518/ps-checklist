### ACM ICPC World Finals 2012

#### Solution sketches

**Disclaimer** *This is an unofficial analysis of some possible ways to solve the problems of the ACM ICPC World Finals 2012. Any error in this text is my error. Should you find such an error, I would be happy to hear about it at `austrin@kth.se`.*

*Also, note that these sketches are just that—sketches. They are not intended to give a complete solution, but rather to outline some approach that can be used to solve the problem. If some of the terminology or algorithms mentioned below are not familiar to you, your favorite search engine should be able to help.*

*Finally, I want to stress that while I’m the one who has written this document, I do not take credit for the ideas behind these solutions—they come from many different people.*

*— Per Austrin*

#### Summary

My guesstimated order for the problems to be solved was BKECLGDAFIHJ. The actual order in which the problems were solved was BDKLCEGIFA, with HJ left unsolved, which means I was less off than usual though I certainly overestimated problem D and underestimated problem E. In terms of number of teams that ended up solving each problem, the numbers were:

<table>
<tr><th>Problem</th><th>A</th><th>B</th><th>C</th><th>D</th><th>E</th><th>F</th><th>G</th><th>H</th><th>I</th><th>J</th><th>K</th><th>L</th></tr>
<tr><th>Solved</th><td>2</td><td>110</td><td>76</td><td>96</td><td>31</td><td>2</td><td>8</td><td>0</td><td>11</td><td>0</td><td>67</td><td>16</td></tr>
<tr><th>Submissions</th><td>51</td><td>202</td><td>251</td><td>278</td><td>300</td><td>29</td><td>45</td><td>12</td><td>113</td><td>0</td><td>289</td><td>90</td></tr>
</table>

In total there were 419 Accepted submissions, 924 Wrong Answer submissions, 243 Time Limit Exceeded submissions and 74 Run Time Errors. The most popular language was C++ by a wide margin: 1459 submissions compared to 220 for Java. There was also one single submission made in C (which was accepted, on problem B).

Congratulations to St. Petersburg State University of IT, Mechanics and Optics, the 2012 ICPC World Champions!

### Problem C: Bus Tour

This is a variant of the TSP problem, with some non-standard constraints on the tour. For standard TSP there is a well-known $O(n^2 2^n)$ solution using dynamic programming. It turns out that we can achieve the same time complexity for this problem but we need to do a little more work.

Let s be either the headquarters or the attraction, X be a subset of hotels, and $i\in X$ be some hotel. Similarly to the usual DP solution, define $C(X,s,i)$ to be the minimum cost of a path that starts in s, goes through all the nodes in X, and ends in i. All such values can be computed using dynamic programming in time $O(n^2 2^n)$.

Next, go over all subsets X of size $\lfloor h/2\rfloor$and compute the length of the minimum tour which uses this specific subset as the first $\lfloor h/2\rfloor$hotels. Given X, the length of the tour can be computed by composing four paths of the form above (this uses that the graph is undirected; if the graph was directed one would have to compute the length of paths that also end at the headquarters/attraction).

<div class="source-page-footer" style="text-align:center">2</div>
