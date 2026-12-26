### Problem G. Database optimization

**Time limit:** 6 seconds  
**Memory limit:** 256 megabytes

Alex worked at a big IT-company called Macrohard. Once, when he faced a large amount of data, he decided to leave this company and develop his own database which would be much better than all existing ones. When he was done with this he realized that the performance of some database queries might be improved. Alex uses AQL (Alex Query Language) which accidentally turned out to be exactly the same as the popular SQL. One of the most important problems he faced was the following.

Consider $n$ objects. The $i$-th object has $k_i$ $(1 \le k_i \le 4)$ properties in the form of `key=value`. Any object can't have two or more properties with the same key. Alex needs to improve the performance of the following query:

`SELECT COUNT(*) FROM Objects WHERE` $key_1 = value_1$ `AND ... AND` $key_l = value_l$  
($1 \le l \le 4$, all keys are distinct)

This means that Alex's database has to find the number of objects which have properties $key_1$, $key_2$, . . . , $key_l$ with the values $value_1$, $value_2$, . . . , $value_l$ respectively. Even if an object has extra properties it should be counted.

Your task is to help Alex to write an efficient program to process such queries.

#### Input

The first line of the input contains a single integer $n$ $(1 \le n \le 5 \cdot 10^4)$ — the number of objects. Following $n$ lines describe objects by their properties. Each line contains the integer $k_i$ $(1 \le k_i \le 4)$ followed by $k_i$ tokens in the form of $key_{i,j} = value_{i,j}$ separated by a single space. Both $key_{i,j}$ and $value_{i,j}$ consist of digits and lowercase Latin letters. The $key_{i,j}$ are distinct for each object. It is possible that different objects have exactly the same set of properties.

The next line of the input contains a single integer $m$ $(1 \le m \le 10^5)$ — the number of queries. The following $m$ lines describe the queries. Each line contains a single integer $l_i$ (the number of properties that describe the $i$-th query) followed by $l_i$ $(1 \le l_i \le 4)$ tokens $key_{i,j} = value_{i,j}$ separated by a single space, where $key_{i,j}$ and $value_{i,j}$ consist of digits and lowercase Latin letters. The $key_{i,j}$ are distinct for each query.

Lengths of $key_{i,j}$ and $value_{i,j}$ both for objects and queries are between 1 and 5 characters inclusive.

#### Output

Print $m$ lines, the $i$-th line should contain the result of the $i$-th query.

#### Examples

#### Sample Input 1

```text
4
3 width=5 ht=3 len=10
2 name=circ rad=5
2 name=circ rad=5
3 name=sqr width=5 ht=3
4
2 ht=3 width=5
1 name=circ
1 name=sqr
2 width=5 ht=03
```

#### Sample Output 1

```text
2
2
1
0
```
