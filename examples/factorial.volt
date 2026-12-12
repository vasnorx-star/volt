fn factorial(n: i64) -> i64 {
    let mut value: i64 = 1;
    let mut counter: i64 = 2;

    while counter <= n {
        value = value * counter;
        counter = counter + 1;
    }

    return value;
}

fn main() -> i64 {
    print(factorial(10));
    return 0;
}
