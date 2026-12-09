// The New York calendar day a moment falls on, as "YYYY-MM-DD": the day reports are limited by and counts are kept by.
const NY = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" });

export const nyDay = (moment) => NY.format(moment);
