ACM ICPC 2015–2016, Northeastern European Regional Contest.  
St. Petersburg – Barnaul – Tbilisi – Tashkent, December 6, 2015

### Problem B. Binary vs Decimal

Input file: `binary.in`  
Output file: `binary.out`

Bruce has recently got a job at NEERC (Numeric Expression Engineering & Research Center) facility, which studies and produces many kinds of curious numbers. His first assignment is to perform a study of bindecimal numbers.

A positive integer is called *bindecimal* if its decimal representation is a suffix of its binary representation; both binary and decimal representations are considered without leading zeros. For example, $10_{10} = 10\mathbf{10}_2$, thus, $10$ is a bindecimal number. The numbers $1010_{10} = 111111\mathbf{0010}_2$ and $42_{10} = 1010\mathbf{10}_{10}$ are, evidently, not bindecimal.

First of all, Bruce is going to create a list of bindecimal numbers. Help him find the $n$-th smallest bindecimal number.

#### Input

The first and the only line contains one integer — $n$ ($1 \leq n \leq 10\,000$).

#### Output

Print one integer — the $n$-th smallest bindecimal number in decimal notation.

#### Sample input and output

`binary.in`

``` text
1
```

`binary.out`

``` text
1
```

`binary.in`

``` text
2
```

`binary.out`

``` text
10
```

`binary.in`

``` text
10
```

`binary.out`

``` text
1100
```

#### Note

Here is a table with the first few numbers which contain only 0’s and 1’s in their decimal representation (it is clear that all other numbers are not bindecimal):

$$\begin{array}{|r|r|l|}
\hline
\text{Decimal} & \text{Binary} & \text{Comment}\\
\hline
1 & \mathbf{1} & \text{1st bindecimal number}\\
\hline
10 & 10\mathbf{10} & \text{2nd bindecimal number}\\
\hline
11 & 10\mathbf{11} & \text{3rd bindecimal number}\\
\hline
100 & 1100\mathbf{100} & \text{4th bindecimal number}\\
\hline
101 & 1100\mathbf{101} & \text{5th bindecimal number}\\
\hline
110 & 1101\mathbf{110} & \text{6th bindecimal number}\\
\hline
111 & 1101\mathbf{111} & \text{7th bindecimal number}\\
\hline
1000 & 111110\mathbf{1000} & \text{8th bindecimal number}\\
\hline
1001 & 111110\mathbf{1001} & \text{9th bindecimal number}\\
\hline
1010 & 111111\mathbf{0010} & \text{Not a bindecimal number}\\
\hline
1011 & 111111\mathbf{0011} & \text{Not a bindecimal number}\\
\hline
1100 & 1000100\mathbf{1100} & \text{10th bindecimal number}\\
\hline
\end{array}$$
