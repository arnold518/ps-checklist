ACM ICPC 2010–2011, Northeastern European Regional Contest  
St Petersburg – Barnaul – Tashkent – Tbilisi, November 24, 2010

### Problem K. K-Graph Oddity

Input file: `kgraph.in`  
Output file: `kgraph.out`

You are given a connected undirected graph with an odd number of vertices. The degree of the vertex, by definition, is the number of edges incident to it. In the given graph the degree of each vertex does not exceed an odd number $k$. Your task is to color the vertices of this graph into at most $k$ distinct colors, so that the colors of any two adjacent vertices are distinct.

The pictures below show two graphs. The first one has 3 vertices and the second one has 7 vertices. In both graphs degrees of the vertices do not exceed 3 and the vertices are colored into at most 3 different colors marked as

![Quoted native vertex-color symbols and connecting punctuation](../assets/86f08e90efd48694050828ee6f5aa9af4ca1ffc37e46c0a27ce08f8c407144af.svg)

![Both complete example graphs with original vertex numbers and colors](../assets/bd85d5a075cf94b43a7a6707b9485fcafbe0f58040a02d89f9676f6f591dbbfe.svg)

#### Input

The first line of the input file contains two integer numbers $n$ and $m$, where $n$ is the number of vertices in the graph ($3\le n\le9999$, $n$ is odd), $m$ is the number of edges in the graph ($2\le m\le100\,000$). The following $m$ lines describe edges of the graph, each edge is described by two integers $a_i$, $b_i$ ($1\le a_i,b_i\le n$, $a_i\ne b_i$) — the vertex numbers connected by this edge. Each edge is listed at most once. The graph in the input file is connected, so there is a path between any pair of vertices.

#### Output

On the first line of the output file write a single integer number $k$ — the minimal odd integer number, such that the degree of any vertex does not exceed $k$. Then write $n$ lines with one integer number $c_i$ ($1\le c_i\le k$) on a line that denotes the color of $i$-th vertex.

The colors of any two adjacent vertices must be different. If the graph has multiple different colorings, print any of them. At least one such coloring always exists.

#### Sample input and output

`kgraph.in`

```text
3 2
1 3
3 2
```

`kgraph.out`

```text
3
1
1
2
```

`kgraph.in`

```text
7 8
1 4
4 2
2 6
6 3
3 7
4 5
5 6
5 2
```

`kgraph.out`

```text
3
1
1
1
2
3
2
2
```
