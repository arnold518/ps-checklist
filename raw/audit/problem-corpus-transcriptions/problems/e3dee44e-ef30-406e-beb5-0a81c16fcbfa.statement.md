![ICPC Foundation, EUC2026 Warsaw and host institution logos](../assets/0466e61eadbc370ea5666ce1d85b86e59ec8ffc229dc91e5380e5e7bb32f7f08.svg)

### C – Copy-paste

**Memory limit: 1024 MB**  
**Time limit: 1 s**  
*EUC 2026*  
*8.02.2026*

John takes security very seriously, so his password is very long: it has $n$ characters. However, he is not very creative, so all characters in the password are the same—the letter $a$. John is very impatient, so he would like to type the password as fast as possible.

He wants to obtain a string consisting of exactly $n$ letters $a$. He can use a sequence of the following actions: “a” (type the letter a), “Ctrl-A” (select everything), “Ctrl-C” (copy to the clipboard), “Ctrl-V” (paste from the clipboard). What is the minimal number of actions needed to achieve the desired result when starting from an empty password box and an empty clipboard?

Below are precise definitions of all four actions John can take in the password box:

- Pressing “a”: If no text is selected, insert the letter $a$ at the position of the cursor (to the left). Otherwise, replace the selected text with the letter $a$. After that, no text is selected and the cursor is positioned at the end of the password box.
- Pressing “Ctrl-A”: Select all text in the password box.
- Pressing “Ctrl-C”: If no text is selected, do nothing. Otherwise, copy the selected text to the clipboard.
- Pressing “Ctrl-V”: If the clipboard is empty, do nothing. Otherwise, if no text is selected, insert the text from the clipboard at the position of the cursor (to the left). Otherwise, replace the selected text with the text from the clipboard. In the end, no text is selected and the cursor is positioned at the end of the password box. The contents of the clipboard do not change.

#### Input

The first and only line of the input contains one integer $n$ ($1 \le n \le 10^{12}$), denoting the desired length of the password.

#### Output

Output one integer, the minimal number of actions needed to type the password with the desired length.

#### Example

For the input data:

``` text
11
```

the correct result is:

``` text
10
```

**Explanation:** John can use the following sequence of actions: a, a, Ctrl-A, Ctrl-C, Ctrl-V, Ctrl-V, Ctrl-V, Ctrl-V, Ctrl-V, a.

![Complete native ICPC sponsor credits and logos](../assets/577c4ec91c38206992860e4b9ffb008cd9b7289f6a418b3b5f8bbcf48cfcfe08.svg)
