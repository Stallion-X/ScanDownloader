from abc import abstractmethod, ABCMeta


class Base(metaclass=ABCMeta):

    @abstractmethod
    def method1(self):
        pass

    def method2(self):
        print('This is a general method.')


class children(Base):

    def method1(self):
        print('This is an abstractmethod.')


child = children()
child.method1()  # This is an abstractmethod.
child.method2()  # This is a general method.