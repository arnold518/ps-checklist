ACM ICPC 2008–2009, Northeastern European Regional Contest  
St Petersburg – Barnaul – Tashkent – Batumi, November 26, 2008

### Problem F. Fibonacci System

Input file: `fibonacci.in`  
Output file: `fibonacci.out`

Little John studies numeral systems. After learning all about fixed-base systems, he became interested in more unusual cases. Among those cases he found a *Fibonacci system*, which represents all natural numbers in an unique way using only two digits: zero and one. But unlike usual binary scale of notation, in the Fibonacci system you are not allowed to place two `1`s in adjacent positions.

One can prove that if you have number $N = \overline{a_{n}a_{n-1}\ldots a_1}_F$ in Fibonacci system, its value is equal to $N = a_{n} \cdot F_{n} + a_{n-1} \cdot F_{n-1} + \ldots + a_{1} \cdot F_{1}$, where $F_{k}$ is a usual Fibonacci sequence defined by $F_{0}=F_{1}=1$, $F_{i}=F_{i-1}+F_{i-2}$.

For example, first few natural numbers have the following unique representations in Fibonacci system:

$$\begin{array}{rcl}
1&=&1_F \\
2&=&10_F \\
3&=&100_F \\
4&=&101_F \\
5&=&1000_F \\
6&=&1001_F \\
7&=&1010_F
\end{array}$$

John wrote a very long string (consider it infinite) consisting of consecutive representations of natural numbers in Fibonacci system. For example, the first few digits of this string are `110100101100010011010`…

He is very interested, how many times the digit `1` occurs in the $N$-th prefix of the string. Remember that the *$N$-th prefix* of the string is just a string consisting of its first $N$ characters.

Write a program which determines how many times the digit `1` occurs in $N$-th prefix of John’s string.

#### Input

The input file contains a single integer $N$ ($0\le N\le 10^{15}$).

#### Output

Output a single integer — the number of `1`s in $N$-th prefix of John’s string.

#### Sample input and output

`fibonacci.in`

``` text
21
```

`fibonacci.out`

``` text
10
```
