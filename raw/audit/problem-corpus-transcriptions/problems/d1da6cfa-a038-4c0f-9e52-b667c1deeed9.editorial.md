# ACM ICPC World Finals 2018

## Solution sketches

**Disclaimer**  
*This is an unofficial analysis of some possible ways to solve the problems of the ACM ICPC World Finals 2018. They are not intended to give a complete solution, but rather to outline some approach that can be used to solve the problem. If some of the terminology or algorithms mentioned below are not familiar to you, your favorite search engine should be able to help. If you find an error, please send an e-mail to austrin@kth.se about it.*

— Per Austrin and Jakub Onufry Wojtaszczyk

## Summary

The problem set this year was a bit harder than in the last few years. This may be a case of the judges having found their way back to a normal difficulty, after having somewhat overdone the easy end of the problem set spectrum for a few years following the way too hard problem set we gave in 2014.

Congratulations to Moscow State University, the 2018 ICPC World Champions!

In terms of number of teams that ended up solving each problem, the numbers were:

| Problem | A | B | C | D | E | F | G | H | I | J | K |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Solved | 106 | 135 | 0 | 5 | 10 | 126 | 7 | 46 | 47 | 0 | 124 |
| Submissions | 262 | 247 | 4 | 15 | 91 | 462 | 75 | 278 | 229 | 1 | 254 |

The most popular language was (as usual) C++ by a wide margin: 1813 submissions, trailed by Java at 101, and only 4 submissions for the other languages (C/Kotlin/Python 2/Python 3).

**A note about solution sizes:** below the size of the smallest judge and team solutions for each problem is stated. It should be mentioned that these numbers are just there to give an indication of the order of magnitude. The judge solutions were not written to be minimal (though some of us may have a tendency to overcompactify our code) and it is trivial to make them shorter by removing spacing, renaming variables, and so on. And of course the same goes for the code written by the teams during the contest!

## Problem D: Gem Island

Shortest judge solution: 1278 bytes. Shortest team solution (during contest): 1050 bytes.

Let us number the islanders $1,2,\ldots,n$ in some fixed order. Let $(g_1,g_2,\ldots,g_n)$ be any integers summing up to $d+n$, with $g_i\geq1$ – a potential distribution of gems after $d$ nights. It turns out the probability the gems are distributed that way after $d$ nights is the same for any distribution.

Let us prove this by induction on $d$. For $d=0$, there is only one distribution $(1,1,\ldots,1)$. For a higher $d$, there are $n$ potential ways to get to $(g_1,g_2,\ldots,g_n)$ – from any distribution where exactly one islander has exactly one gem less. The probability that we get from $(g_1,g_2,\ldots,g_k-1,\ldots,g_n)$ to $(g_1,g_2,\ldots,g_n)$ is $(g_k-1)/(n+d-1)$ – one of the $g_k-1$ has to be the one to split. Since the probability for each distribution for $d-1$ is some fixed $p$ by the inductive hypothesis, the total probability of getting to $(g_1,g_2,\ldots,g_n)$ is

$$\sum_k p\frac{g_k-1}{n+d-1}=\frac{p}{n+d-1}\sum_k(g_k-1).$$

And the sum of all $g_k-1$ is $d$ – the number of gems over the first one that all the islanders have (technically, we also need to exclude the distributions where $g_k=1$ from the sum, since $(g_1,g_2,\ldots,0,\ldots,g_n)$ is not a valid distribution, but the probability of that distribution is multiplied by $g_k-1=0$ in the sum anyway, so it does not matter).

With that observation, we are prepared to calculate the expected value we are being asked for. Since all the distributions are equally probable, we can instead calculate the sum of the number of gems the $r$ richest islanders have, over all possible distributions, and then divide by the number of all possible distributions. The number of ways to assign $d$ gems to $n$ people is $\binom{n+d-1}{d}$, and we can precalculate all the binomial coefficients in quadratic time and memory, so let’s just look at the sum.

Let us denote the sum over all legal distributions of $n+d$ gems to $n$ people of the number of gems the $r$ richest people have by $S(n,d)$. We can write a recursion for $S(n,d)$. If $n\leq r$, $S(n,d)=n+d$.

For larger $n$, there is a contribution coming from the first gems of every islander – that is obviously $r\binom{n+d-1}{d}$. On top of that, we have some islanders that have only one gem – their contribution is finished – and some that have more gems. These islanders that have more gems, after removing their first gem, still have a valid distribution of the remaining $d$ gems. So, if we fix $g$ – the number of islanders that have exactly one gem – the remaining contribution is $\binom{n}{g}S(n-g,d-n+g)$. This gives us a recursion formula for $S(n,d)$:

$$S(n,d)=\binom{n+d-1}{d}r+\sum_{g=0}^{n}\binom{n}{g}S(n-g,d-n+g).$$

This recursion formula translates to a dynamic program for calculating $S(n,d)$ in time $O(n^2d)$, which is fast enough. Even less efficient solutions (with an extra log factor in there) had a chance to pass if efficiently implemented.

This problem can be solved even faster. For instance, a quadratic-time solution, communicated to us by Petr Mitrichev, goes roughly as follows. Let $V(k,y)$ be the number of distributions for which exactly $k$ islanders have at least $y$ gems. We have

$$S(n,d)=\sum_{k,y\geq1}\min(k,r)V(k,y).$$

If we denote by $W(k,y)$ the number of distributions where at least $k$ islanders have at least $y$ gems, then $V(k,y)=W(k,y)-W(k+1,y)$. And $W(k,y)$ can be calculated from the inclusion-exclusion principle as

$$W(k,y)=\sum_{\ell\geq k}(-1)^{\ell-k}\binom{\ell-1}{k-1}\binom{n}{\ell}\binom{n+d-\ell(y-1)-1}{d-\ell(y-1)}.$$

The proofs of these equalities, as well as of the fact that the resulting algorithm is quadratic, are left as an exercise to the reader.
