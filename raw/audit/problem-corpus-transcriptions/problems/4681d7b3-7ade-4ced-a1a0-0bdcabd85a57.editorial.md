NEERC 2010 Problem Review

© Roman Elizarov

### Binary Operation

- Write a procedure to compute for single digits:

  $$
  \begin{array}{l}
  a_0*a*a*\ldots*a\\
  \phantom{a_0*}\texttt{\textbackslash------------/}\ c\ \text{times}
  \end{array}
  $$

  - Repeat multiplies until it loops (after at most 10 muls)
  - Use offset and period length to compute the result
- Write a procedure to compute for single digits:

  $$
  \begin{array}{l}
  a_0*a'*(a+1)'*\ldots*b'\\
  \phantom{a_0*}\texttt{\textbackslash--------------------/}\ d\ \text{times}
  \end{array}
  $$

  where +1 wraps to 0;

  and $a'$ means “$a*a*\ldots*a$” $c$ times (as above)

  - Compute loop similarly (can be as long as 100)

#### Binary Operation: altogether

- Compute the result digit by digit using two of the above procedures
  - For a digit $i$, round the number $a$ up and $b$ down to the nearest multiply of $10^i$
  - Represent the number range $[a,b]$ as:
    - $\text{X..XX}a\text{XX..X}$
    - $\text{X..XX}(a+1)\text{00..0}$
    - $\text{X..XX}b\text{00..0}$
    - $\text{X..XX}b\text{XX..X}$
