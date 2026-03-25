from src.global_utils import config

class ValueOutOfRangeError(Exception):
    pass

class bint:
    """Wrapper class for integers. Used to avoid over/underflows when generating programs."""
    def __init__(self, value):
        self.min_val = config.get("MIN_INT_VAL")
        self.max_val = config.get("MAX_INT_VAL")
        self.value = value

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, new_value):
        v = new_value
        # avoid nesting bints (e.g. `bint(bint(42))`)
        while isinstance(v, bint):
            v = v.value
        if not (self.min_val <= v <= self.max_val):
            raise ValueOutOfRangeError(f"Value {v} out of range [{self.min_val}, {self.max_val}]")
        self._value = v

    def __neg__(self):
        return bint(-self.value)

    def __add__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value + other)

    def __radd__(self, other):
        return self.__add__(other)

    def __sub__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value - other)

    def __rsub__(self, other):
        return bint(other - self.value)

    def __mul__(self, other):
        if isinstance(other, bint):
            other = other.value
        # for list constructor expressions like `[42] * 3`
        if isinstance(other, list):
            return self.value * other
        return bint(self.value * other)

    def __rmul__(self, other):
        return self.__mul__(other)

    def __floordiv__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value // other)

    def __rfloordiv__(self, other):
        return bint(other // self.value)

    def __truediv__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value / other)

    def __rtruediv__(self, other):
        return bint(other / self.value)

    def __mod__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value % other)

    def __rmod__(self, other):
        return bint(other % self.value)

    def __pow__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value ** other)

    def __rpow__(self, other):
        return bint(other ** self.value)

    def __eq__(self, other):
        if isinstance(other, bint):
            other = other.value
        return self.value == other

    def __ne__(self, other):
        return not self.__eq__(other)

    def __lt__(self, other):
        if isinstance(other, bint):
            other = other.value
        return self.value < other

    def __le__(self, other):
        if isinstance(other, bint):
            other = other.value
        return self.value <= other

    def __gt__(self, other):
        if isinstance(other, bint):
            other = other.value
        return self.value > other

    def __ge__(self, other):
        if isinstance(other, bint):
            other = other.value
        return self.value >= other

    def __and__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value & other)

    def __rand__(self, other):
        return self.__and__(other)

    def __or__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value | other)

    def __ror__(self, other):
        return self.__or__(other)

    def __xor__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value ^ other)

    def __rxor__(self, other):
        return self.__xor__(other)

    def __invert__(self):
        return bint(~self.value)

    def __lshift__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value << other)

    def __rlshift__(self, other):
        return bint(other << self.value)

    def __rshift__(self, other):
        if isinstance(other, bint):
            other = other.value
        return bint(self.value >> other)

    def __rrshift__(self, other):
        return bint(other >> self.value)

    def __repr__(self):
        return f"bint({self.value})"

    def __repr__(self):
        return f"bint({self.value})"
