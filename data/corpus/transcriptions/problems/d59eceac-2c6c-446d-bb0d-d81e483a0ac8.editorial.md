![Original ICPC Asia Taichung 2024 publication banner.](../assets/16bed75447742a03264b65e8ce8b5f7ffaa2ff4f6b5aca0e22f4b6af2eb295c2.png)

## 2024 ICPC Asia Taichung Regional Contest

### Problem Analysis and Hints

![Published problem title and task-author table, including its credit marker.](../assets/74f839fb1dd24720f07663d4241df528723bd5090924dbb1443543c4336d8ea2.png)

\*: Task authors contributed the main idea to each problem. The tasks (including the task descriptions, test data, and solution programs) are parepared and polished by the entire contest judge team and ChatGPT.

The judges would also like to thank Po-Yu Chou, Yu-Hsun Chiang, Li-Yuan Chiang, Nikil Roashan Selvam, Conor Kennedy, and Misha Ivkov for their valuable feedback to the tasks.

<p align="center">1</p>

### Problem E: Beautiful Array

The simplest solution is to make the array $[b,b,3a-2b]$. The mean is $a$ because the sum is $3a$. The median is $b$ because the middle element after sorting the array is always $b$.

**Task Author’s Remark.** There is no “correct” thinking process, and not all observations are useful. Try to get the most out of the given rules. For example, rephrasing the rules (if mean $=a$, then sum $=a\times$ array length), discovering hidden properties (if more than half elements are $b$, then median $=b$), making new rules as combination of known rules (if more then half but not all elements are $b$, you can set the remaining elements to get desired sum), and so on. Through practicing, more and more approaches will be available and eventually become your “intuition”.

<p align="center">3</p>
