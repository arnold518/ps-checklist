![Original ICPC 2024–2025 Latin America Championship header artwork, foundation and sponsor marks, with native colors and alpha-bearing image retained.](../assets/76f44982133e7c9f7f48e12cf3b850335faf09503dbe35b2cb4d3a4fb54a439d.svg)

# Problems and Statistics

March 16, 2025

---

<!-- Physical source PDF page 75. -->

### Problem E - Exciting Business Opportunities

Author: Roberto Sales

---

<!-- Physical source PDF page 76. -->

### Problem E - Exciting Business Opportunities

Author: Roberto Sales

#### Description

You are given a tree and a list of operations:

- Open a business in node $X$
- Add a sponsor in node $X$

A continuous sub-array is *good* if, when considering operations
only in this range, all the opened businesses in it are in the path
between at least two sponsors.

For each $1\le i\le N$, compute the length of the largest good
sub-array starting at $i$.

---

<!-- Physical source PDF page 77. -->

### Problem E - Exciting Business Opportunities

Author: Roberto Sales

#### Solution Idea

- For a business operation on node $B_i$, find the two sponsors on
  each side (left and right separately) such that they belong to
  different sub-trees of $B_i$.

![Original timeline with all ellipses, circled L₂, L₁, red Bᵢ, R₁ and R₂ labels.](../assets/84629e18ecd0656286ed38245570ad2efe4560b3dba3bc51a55a374c83b77aaa.svg)

- These positions can be computed for each $B_i$ by using a
  segment tree.

---

<!-- Physical source PDF page 78. -->

### Problem E - Exciting Business Opportunities

Author: Roberto Sales

#### Solution Idea

- Given a fixed start for the good sub-array, the node $B_i$ might
  cause some end positions to become invalid. Be careful of
  sponsors that are in the same node as a business:
  - If we start in $[0,L_2]$, the node $B_i$ doesn’t break any endings.
  - If we start in $(L_2,L_1]$, we can’t finish in $[B_i,R_1)$. You should
    be careful when $L_1$ and $R_1$ belong to the same sub-tree.
  - If we start in $(L_1,B_i]$, we can’t finish in $[B_i,R_2)$.

![Original timeline with all ellipses, circled L₂, L₁, red Bᵢ, R₁ and R₂ labels.](../assets/f48cac975cacb1545d290d790d488e0234d19168cd64ed08f159ea18d3f5d14c.svg)

---

<!-- Physical source PDF page 79. -->

### Problem E - Exciting Business Opportunities

Author: Roberto Sales

#### Solution Idea

- Use a sweep line fixing the start of the sub-array while
  maintaining, for each position, whether it’s a valid ending
  position.
  - Segment tree lazy of range addition, or simple segment tree
    with minimum prefix sum
- There is an alternative solution using divide and conquer.

---

<!-- Physical source PDF page 80. -->

### Problem E - Exciting Business Opportunities: Statistics

Author: Roberto Sales

#### First AC

| | |
| --- | --- |
| Team | ? |
| Time | ? |

| | |
| --- | --- |
| **Number of Submissions** | 1 |
| **Number of Accepts** | ? (no submissions) |
| **Teams that attempted** | 1 |
| **Teams that got it** | ? (no submissions) |
| **Submissions after frozen** | 1 |
