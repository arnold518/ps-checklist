## Central European Olympiad in Informatics 2026

Day 2 - solutions

### Flower Cutting

The edge growing process adds diagonals to every square (cycle on 4 nodes) and turns it into a clique on 4 nodes. If a part of the graph is sufficiently dense, it will grow into a clique. Any edge that is not a part of some clique can not be regrown and therefore can not be removed. Maximal cliques can’t share an edge because they would merge into a larger clique. However, they can share nodes. We need to efficiently find maximal cliques in the graph and figure out how many edges are needed to start the regrowth of a clique of a given size.

**subtask 1** There are very few edges, therefore we can consider removing all $2^M$ subsets of them and simulate the regrowing of the tree.

**subtask 2** The graph is one large clique. We can derive a formula for the number of remaining edges in pruned cliques. Consider a pruned graph that will regrow into a clique of size $c$. Can we adapt this solution so that it will regrow into a clique of size $c+1$ or $c+2$? If we want to extend this graph with one node, we can attach it to any two existing nodes. The missing edges to all other nodes will regrow. However, if we want to extend it with two nodes, we can be more efficient with just three new edges — attach each of them with one edge to existing graph and use the third edge to connect them with each other. You can see that all other edges will again regrow. Therefore, the optimal structure can have a ladder structure. The number of remaining edges for a clique with $c$ nodes is:

$$f(c)=\begin{cases}3c/2-2,&\text{if }c\text{ is even}\\3(c-1)/2,&\text{if }c\text{ is odd}\end{cases}$$

Proving that this intuitive approach is indeed optimal is rather tricky. The easiest method to convince yourself is to simply submit a solution for this subtask.

**subtask 3** The degree of each node is limited to 7, therefore the number of edges can’t exceed $4N$. This allows less efficient searches for cliques in the graph (e.g. in $O(M^2)$) and non-explicit formulas for the number of edges in a pruned clique because the size of a clique can’t exceed $\sqrt{M}=2\sqrt{N}$.

**subtask 4** This subtask allows potential less efficient polynomial solutions with higher exponents.

**subtask 5** In this subtask we’re dealing with a large number of edges, therefore we will need a efficient way of finding all maximal cliques. We also need to be careful that we don’t consider the same clique multiple times. We can iterate over every edge $(a,b)$ and look for cliques where this is the smallest edge. We need to find all common neighbors of $a$ and $b$. Because the graph is a result of a completed growth, we know that they form a clique. We already know the minimum number of edges required to regrow a clique. To prevent considering the same clique multiple times, we can iterate over all edges that are part of the discovered clique and mark them as visited. This finds all cliques in $O(MN)$.

<p align="center">1</p>
