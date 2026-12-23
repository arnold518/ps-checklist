<!-- native page 1 -->
### 2025 ICPC 国际大学生程序设计竞赛

### 东亚区决赛（EC-Final）

SUA 程序设计竞赛命题组

2026 年 2 月 2 日


*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*

<!-- native page 40 -->
### L. Logical Resonance

#### 题意

- 现在有两种类型的树 *Tree 1* 以及 *Tree 2*，且节点数均为 $n$。
- *Tree 1* 满足根节点为 $1$，其余节点 $i$ 的父亲均为编号比它小的节点 $p_i$。
- *Tree 2* 满足根节点为 $n$，其余节点 $i$ 的父亲均为编号比它大的节点 $q_i$。
- 现在需要构建一个 *Tree 1* 到 *Tree 2* 的双射，并且满足对于任意节点 $i$，$i$ 在 *Tree 1* 中为叶子 $\Longleftrightarrow$ $i$ 在 *Tree 2* 中为非叶子。
- $n\le10^3$，$\sum n^2\le10^7$。

*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*

<!-- native page 41 -->
### L. Logical Resonance

#### 方法一：

- *Tree 1* 映射到 *Tree 2*。
- 先递归构造 $n-1$ 的部分，然后令 $q_{n-1}=n$。
- 假设 *Tree 1* 中 $p_n=las$，拉出 *Tree 2* 中 $las$ 开始的链：

$$
\boxed{a_0=las}\to a_1\to a_2\to\cdots\to\boxed{a_m=n-1}\to\boxed{a_{m+1}=n}。
$$

- 把非链上的所有满足 $q_i=a_t$ 的节点 $i$，把它们的父亲指向链上的下一个节点，即 $q_i=a_{t+1}$。

![原题解中的 Tree 1、Tree 2 和 Tree 2 (Updated) 三幅树图，保留节点颜色、标号、虚线、箭头和灰色变换箭头。](../assets/a18ebdfe17f3bb5824451783b6fa7fcffb27e9f251ae8a252486913fd2449942.svg)

*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*

<!-- native page 42 -->
### L. Logical Resonance

#### 方法一：

- *Tree 2* 映射到 *Tree 1*。（把前面部分逆操作一下）
- 记重儿子为标号最大的儿子，可以发现在 *Tree 1* 映射到 *Tree 2* 的每一个步骤结束时，$\boxed{a_0=las}\to a_1\to a_2\to\cdots\to\boxed{a_m=n-1}\to\boxed{a_{m+1}=n}$ 一定是根开始的重链。
- 把 *Tree 2* 从根开始的重链找出来，循环上移，然后把叶子节点（变成了 $n$）去掉。
- 假设重链的最小值为 $las$。*Tree 1* 添加边 $p_n=las$。
- 用操作后的 *Tree 2* 递归构造出 *Tree 1* 的 $n-1$ 部分。

*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*

<!-- native page 43 -->
### L. Logical Resonance

#### 方法二：

- *Tree 1* 映射到 *Tree 2*。
- 初始 *Tree 2* 为空。从 $n$ 到 $1$ 考虑 *Tree 1* 的每个非叶子 $x$，其儿子为 $s_1,s_2,\ldots,s_m$。
- 把当前 *Tree 2* 这些点对应的当前连通块的根 $root(s_i)$ 从小到大串起来，同时 $root(s_i)$ 中最小的作为 $x$ 在 *Tree 2* 里的父亲。
- 形式化地讲，假设 $\{root(s_i)\}$ 从小到大为 $b_1,b_2,\ldots,b_m$，那么令 $q_{b_i}=b_{i+1}$，且 $q_x=b_1$。

*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*

<!-- native page 44 -->
### L. Logical Resonance

#### 方法二：

- *Tree 2* 映射到 *Tree 1*。
- 初始 *Tree 1* 为空。从 $n$ 到 $1$ 考虑 *Tree 2* 的每个叶子 $y$，从 $y$ 沿着 *Tree 2* 往上爬直到有一个祖先 $u$ 有比 $y$ 更小的后代。
- 假设 $y$ 往上爬到 $u$ 路径上的节点为 $t_0=y,t_1,t_2,\ldots,t_{m-1},t_m=u$，每个点 $t_i$ 在 *Tree 1* 中的当前连通块的根为 $root(t_i)$。
- 将 $root(t_1),root(t_2),\ldots,root(t_m)$ 在 *Tree 1* 的根均设为 $y$。

*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*

<!-- native page 45 -->
### Thank you!


*SUA 程序设计竞赛命题组*

*2025 ICPC 国际大学生程序设计竞赛东亚区决赛（EC-Final）*
