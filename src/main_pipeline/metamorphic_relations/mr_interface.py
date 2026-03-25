from abc import ABC, abstractmethod
import random

class MutationNotPossibleException(Exception):
    pass

class MetamorphicRelation(ABC):
    local_random = None

    def __init__(self, random_seed):
        self.local_random = random.Random(random_seed)
        super().__init__()

    @abstractmethod
    def mutate(self, tree, number_of_mutations):
        raise NotImplementedError
