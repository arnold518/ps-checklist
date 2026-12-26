Southeastern European Regional Programming Contest  
Bucharest, Romania – Vinnytsya, Ukraine  
October 21, 2017

### Problem J. Cunning Friends

Input File: J.in  
Output File: standard output  
Time Limit: 2 seconds (C/C++)  
Memory Limit: 64 megabytes

Anthony and his friends Ben and Chris decided to play a game. They have **N** piles of stones such that the $\boldsymbol{i}^{th}$-pile contains $\mathbf{A_i}$ stones. In one move a player chooses one pile and may take any non-zero number of stones from it. The players take turns. Anthony goes first then Ben and then Chris. If some player cannot make a move (no more stones exist) he loses. Ben colluded with Chris so their goal is to make Anthony lose. But Anthony doesn't want to lose. You have to find out if Anthony can avoid defeat if all players play optimally.

#### Input

The first line contains one integer **N** ($1 \le \mathbf{N} \le 10^5$).

The next line contains **N** integers $\mathbf{A_i}$ $(1 \le \mathbf{A_i} \le 10^9)$.

#### Output

Print "Lose" if Anthony will lose in this game and "Win" otherwise.

#### Sample Input 1

```text
3
2 2 1
```

#### Sample Output 1

```text
Win
```

#### Sample Input 2

```text
2
4 7
```

#### Sample Output 2

```text
Lose
```
