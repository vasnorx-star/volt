fn absolute_value(n: i64) -> i64 {
    if n < 0 {
        return -n;
    } else {
        return n;
    }
}

fn main() -> i64 {
    print(absolute_value(-42));
    return 0;
}
