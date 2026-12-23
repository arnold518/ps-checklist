![Original vector Universal Cup logo from this task publication header.](../assets/4695810727dacca5582dd84942c300c600c61731b715e0e8180e6d1cc25031e2.png)

The 1st Universal Cup

Stage 6: Taiwan, Mar 4-5, 2023

### Problem B. Multi-Ladders

Let $G$ be an undirected graph, and let $\lambda$ be the number of colors that we have available for properly coloring the vertices of $G$. The objective is to find a polynomial function $P(G,\lambda)$, in the variable $\lambda$, called the chromatic polynomial of $G$, that will tell us in how many different ways we can properly color the vertices of $G$, using at most $\lambda$ colors.

Using the deletion-contraction as described in the Wikipedia entry, we define the deletion edge $(u,v)$ be the edge at the top of the ladder and let $G_n$ be the ladder graph. Then we have $P(G_n,\lambda)=P(G_n-uv,\lambda)-P(G_n|uv,\lambda)$. But $G_n-uv$ is a ladder graph of height $n-1$ with two pendant vertices at the top. Each of these can be colored using any one of $\lambda-1$ colors, since they only need to differ in color from the vertex where they are attached to the ladder and there is no edge between them. Therefore, the following holds: $P(G_n-uv,\lambda)=(\lambda-1)^2P(G_{n-1},\lambda)$. The graph $G_nuv$ has a vertex merged to the top two vertices to form a triangle. This vertex must have a different color from the two vertices where it is attached to the ladder. Hence, $P(G_n|uv,\lambda)=(\lambda-2)P(G_{n-1},\lambda)$. By combining the above two observations, we have $P(G_n,\lambda)=((\lambda-1)^2-(\lambda-2))P(G_{n-1},\lambda)=(\lambda^2-3\lambda+3)P(G_{n-1},\lambda)$.

Note that the base case of the ladder graph of height one is a path on two vertices and has $\lambda(\lambda-1)$ colorings. Therefore,

$$P(G_n,\lambda)=\lambda(\lambda-1)(\lambda^2-3\lambda+3)^{n-1}\qquad(1)$$

On the other hand, the chromatic polynomial $P(C_k,\lambda)$ for the cycle graph $C_k$ is well-known as

$$P(C_k,\lambda)=(\lambda-1)^k+(-1)^k(\lambda-1)\qquad(2)$$

for all positive integers $k\ge1$ 1. We also need the following property 2. Let $G$ be an undirected graph with subgraphs $G_1$ and $G_2$. If $G=G_1\cup G_2$ and $G_1\cap G_2=K_2$, for some positive integer $n$, then

$$P(G,\lambda)=\frac{P(G_1,\lambda)\cdot P(G_2,\lambda)}{\lambda(\lambda-1)}\qquad(3)$$

#### Algorithm for Solving the Problem

Given $k$ for a $k$-regular polygon $C_k$, $n$ for a ladder graph $L_n$, and the number of available colors $m$, the proposed algorithm is described as follows:

**Step 1:** Let $G_0=C_k\cup L_n$, where $C_k\cap L_n$ is an edge. Compute $P(G_0,\lambda)=\frac{P(C_k,\lambda)\cdot P(L_n,\lambda)}{\lambda(\lambda-1)}$ using Equations 1–3.

**Step 2:** For $i=1$ to $k$, execute the following three operations: (1) compute $P(G_i,\lambda)=\frac{P(G_{i-1},\lambda)\cdot P(L_n,\lambda)}{\lambda(\lambda-1)}$ using Equation 3. (2) $i:=i+1$.

**Step 3:** Let $\lambda=m$ and return the value $P(G_k,m)$.

1. Korean J. Math. 27 (2019), No. 2, pp. 525–534 https://doi.org/10.11568/kjm.2019.27.2.525
2. Ralph P. Grimaldi, Discrete and Combinatorial Mathematics: An Applied Introduction, Chapter 6, PEARSON.

<p align="center">Page 1 of 3</p>
