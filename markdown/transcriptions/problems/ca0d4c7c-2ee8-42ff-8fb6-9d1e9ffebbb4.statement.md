Southeastern European Regional Programming Contest  
Bucharest, Romania – Vinnytsya, Ukraine  
October 21, 2017

### Problem I. Tetris

Input File: I.in  
Output File: standard output  
Time Limit: 2.5 seconds (C/C++)  
Memory Limit: 512 megabytes

Sonya is looking through her old toys. Among cubes and dolls she found the old video game Tetris she loved playing with. This Tetris is quite unusual, it has pieces of **10** different shapes and a grid of width **3** and height **10**. You can imagine the game as an infinite stream of incoming pieces in which a sequence **a** is repeated continuously.

The girl decides to play Tetris. Before a piece falls down, Sonya can rotate it by any angle divisible by **90** degrees, but she can't flip it over. If all the cells in a row are covered, the row disappears, and all the rows on top of it fall down, emptying the row above them. The game is over when there is no more room for the next piece on the grid.

Sonya is smarter now, and she wants to maximize the number of incoming pieces before the game is over. The game might also never end. In this case you should tell Sonya not to start playing.

![The ten shapes on 3 by 3 squares, rows from top to bottom, X is a filled square. 0: .X. XXX .X.; 1: XXX X.. X..; 2: XX. .XX ..X; 3: .XX .X. XX.; 4: XX. .X. .XX; 5: .X. .X. XXX; 6: .X. XXX .XX; 7: .X. .XX XX.; 8: .XX XXX XX.; 9: ..X XXX XX.](../assets/aac3f62075d4238b3c20bfeffd163305922381f0e14b28f4e335e61f95744b8f.png)

#### Input

The first line contains the integer **n** ($1 \le \mathbf{n} \le 50$) - the length of the sequence **a**

The second line contains **n** integers $\mathbf{a_i}$ $(0 \le \mathbf{a_i} \le 9)$ - the elements of the sequence **a**

#### Output

Print one number - the maximum number of pieces that will fall down before game termination or -1, if it is possible to play and get an infinite number of pieces falling down.

#### Sample Input 1

```text
1
0
```

#### Sample Output 1

```text
4
```

#### Sample Input 2

```text
2
3 4
```

#### Sample Output 2

```text
12
```

#### Sample Input 3

```text
3
5 1 1
```

#### Sample Output 3

```text
-1
```
