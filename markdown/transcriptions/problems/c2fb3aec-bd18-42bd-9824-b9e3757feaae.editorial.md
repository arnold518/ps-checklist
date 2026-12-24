NEERC 2010 Problem Review

© Roman Elizarov

### K-Graph Oddity

- If an on an odd K-Graph at least one node has the degree *strictly less* than $k$
- Run DFS starting from this node
- When backing out from DFS color each node
  - Each node in DFS tree will have strictly less than $k$ children, so a unique color can be always found
