2021-2022 ICPC, Northern Eurasia, Southern and Volga Russian Regional Contest

Saratov, Russia, November 21, 2021

# Problem E. Request Throttling

Author: Dmitry Klenov

Preparation: Dmitry Klenov

The first step required to solve this problem is to go through a pretty long statement (it seems that the length of the statement is the main reason why this problem was not getting a lot of accepted solutions). The problem asks us to maintain the throttling limits and the number of processed queries for several IPv4 subnets, and update them when a request appears.

Firstly, it is impossible to explicitly store the number of requests for each subnet, since there are about $2^{33}$ different subnets. Instead, we will use an associative data structure (`map` in C++, `dict` in Python, `HashMap` or `TreeMap` in Java, etc.) to store the subnets where at least one request appeared, and if we need to find out the number of requests for some subnet which doesn’t appear in our data structure, we know that it is 0.

Secondly, we need to find an easy way to iterate through all parent subnets of a given IP address. One of the solutions to this subproblem is to convert each IP address into an integer using the formula given in the statement, and obtain the $i$-th parent subnet by, for example, applying bitwise AND with an integer such that its $i$ least significant bits are zeroes, and the next $32-i$ bits are ones. Then, we can easily check the throttling limits and the number of processed requests for parent subnets of an IP address, and update them if a request passes.

Small implementation note: it is possible to store all addresses and subnet IDs in 32-bit integers, but you have to take care of integer overflow (for example, overflow is processed differently in `int` and unsigned int types in C++, and this can cause some unexpected behavior). One of the ways to handle these overflow issues is to use 64-bit integers instead of 32-bit ones.
