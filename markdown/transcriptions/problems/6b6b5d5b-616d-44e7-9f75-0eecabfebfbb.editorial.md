ICPC 2020–2021, NERC – Northern Eurasia Finals

Online, December 13, 2020

### Problem C. Color the Tree

*Problem author: Andrew Stankevich; Problem developer: Borys Minaiev*

Let’s solve the task recursively. To build the solution for some node, we need to build solutions for all children, join them, and add the current vertex. By the solution for a node we mean a list of states, where each state represents a color of each node in the subtree. Obviously, two neighbor states should have exactly one vertex with different colors. Also, all states of the solution should be unique.

Solution for the leaf is just two states — this vertex colored red and green.

Let’s say we have solutions for two children represented by lists of states $s_1,s_2,\ldots,s_n$ and $t_1,t_2,\ldots,t_m$. We can build a solution for two subtrees by merging the lists this way:

- $(s_1,t_1)$
- $(s_1,t_2)$
- $\ldots$
- $(s_1,t_m)$
- $(s_2,t_m)$
- $(s_2,t_{m-1})$
- $\ldots$
- $(s_2,t_1)$
- $(s_3,t_1)$
- $(s_3,t_2)$
- $\ldots$
- $(s_n,t_m)$ or $(s_n,t_1)$

You can check that this list satisfies the requirements to be the solution for two nodes. In a similar way, all children of the node could be merged.

To add the current vertex to the solution of all children, we can simply add the current vertex colored red to all states, and also prepend one additional state with all vertices colored green.

It is easy to prove that solution constructed this way gives the longest possible sequence of operations because it iterates over all possible valid colorings of the tree.
