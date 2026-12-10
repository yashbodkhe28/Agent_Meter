def count_lucky(n):
    return sum(1 for i in range(1, n + 1) if sum(map(int, str(i))) % 7 == 0)
