"""定义 PMX 姿态计算复用的 xyzw 变换运算。"""

from math import asin, atan2, cos, hypot, pi, sin, tau

from ..vmd.vmd_frame_codec import Quaternion, Vec3
from ..vmd.vmd_rotation import VmdRotation


class PmxKinematicsMath:
    """提供 PMX 原生坐标中的刚性变换组合。"""

    @staticmethod
    def add(left: Vec3, right: Vec3) -> Vec3:
        """逐分量相加两个三维向量。"""
        return left[0] + right[0], left[1] + right[1], left[2] + right[2]

    @staticmethod
    def subtract(left: Vec3, right: Vec3) -> Vec3:
        """逐分量相减。"""
        return left[0] - right[0], left[1] - right[1], left[2] - right[2]

    @staticmethod
    def scale(vector: Vec3, factor: float) -> Vec3:
        """按系数缩放向量。"""
        return vector[0] * factor, vector[1] * factor, vector[2] * factor

    @staticmethod
    def dot(left: Vec3, right: Vec3) -> float:
        """计算两个三维向量的点积。"""
        return left[0] * right[0] + left[1] * right[1] + left[2] * right[2]

    @staticmethod
    def cross(left: Vec3, right: Vec3) -> Vec3:
        """计算两个三维向量的叉积。"""
        x, y, z = left
        a, b, c = right
        return y * c - z * b, z * a - x * c, x * b - y * a

    @staticmethod
    def axis_angle(axis: Vec3, angle: float) -> Quaternion:
        """由单位轴和弧度构造四元数。"""
        x, y, z = axis
        sine = sin(angle / 2)
        return x * sine, y * sine, z * sine, cos(angle / 2)

    @classmethod
    def fixed_axis(cls, rotation: Quaternion, axis: Vec3) -> Quaternion:
        """取四元数绕指定固定轴的扭转分量。"""
        direction = VmdRotation.unit_vector(axis)
        projection = cls.dot((rotation[0], rotation[1], rotation[2]), direction)
        length = hypot(projection, rotation[3])
        if length < 1e-12:
            return 0.0, 0.0, 0.0, 1.0
        return (*cls.scale(direction, projection / length), rotation[3] / length)

    @classmethod
    def euler_xyz(cls, angles: Vec3) -> Quaternion:
        """按 X、Y、Z 顺序施加以弧度表示的外禀旋转。"""
        x, y, z = angles
        return cls.multiply(
            cls.axis_angle((0, 0, 1), z),
            cls.multiply(cls.axis_angle((0, 1, 0), y), cls.axis_angle((1, 0, 0), x)),
        )

    @staticmethod
    def _euler_angles(rotation: Quaternion, previous: Vec3) -> Vec3:
        x, y, z, w = rotation
        middle = 2 * (w * y - z * x)
        if abs(middle) >= 1 - 1e-12:
            # 奇异位置保留上一轮的 Z 角并求对应的 X 角。
            sign = 1 if middle > 0 else -1
            return 2 * atan2(x, w) + sign * previous[2], sign * pi / 2, previous[2]
        return (
            atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)),
            asin(middle),
            atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)),
        )

    @classmethod
    def limit_angles(
        cls, rotation: Quaternion, low: Vec3, high: Vec3, previous: Vec3
    ) -> Vec3:
        """选取接近上一轮的等价角度并夹在指定区间。"""
        x, y, z = cls._euler_angles(rotation, previous)
        candidates: list[tuple[float, float, Vec3]] = []
        for branch in ((x, y, z), (x + pi, pi - y, z + pi)):
            row: list[float] = []
            outside = change = 0.0
            for angle, lower, upper, old in zip(
                branch, low, high, previous, strict=True
            ):
                # 同一个旋转可有多个相差整圈的角度表示。
                near = angle + round((old - angle) / tau) * tau
                middle = (lower + upper) / 2
                in_range = angle + round((middle - angle) / tau) * tau
                chosen = min(
                    (near, in_range),
                    key=lambda value: (
                        max(lower - value, value - upper, 0),
                        abs(value - old),
                    ),
                )
                bounded = min(max(chosen, lower), upper)
                outside += (bounded - chosen) ** 2
                change += (bounded - old) ** 2
                row.append(bounded)
            candidates.append((outside, change, (row[0], row[1], row[2])))
        return min(candidates)[2]

    @staticmethod
    def multiply(left: Quaternion, right: Quaternion) -> Quaternion:
        """先应用右侧四元数再应用左侧四元数。"""
        return VmdRotation.unit(VmdRotation.multiply(left, right))

    @staticmethod
    def rotate(rotation: Quaternion, vector: Vec3) -> Vec3:
        """用 xyzw 单位四元数旋转向量。"""
        return VmdRotation.rotate(rotation, vector)

    @classmethod
    def compose(
        cls,
        parent_translation: Vec3,
        parent_rotation: Quaternion,
        local_translation: Vec3,
        local_rotation: Quaternion,
    ) -> tuple[Vec3, Quaternion]:
        """将局部刚性变换组合到父级模型空间。"""
        translated = cls.rotate(parent_rotation, local_translation)
        return (
            cls.add(parent_translation, translated),
            cls.multiply(parent_rotation, local_rotation),
        )
