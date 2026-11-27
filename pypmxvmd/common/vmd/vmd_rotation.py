"""为骨骼采样与视线计算提供同一套 xyzw 旋转运算。"""

from math import acos, hypot, sin

from ..io.vmd_codec import VmdEncodingError
from .vmd_frame_codec import Quaternion, Vec3, VmdFrameCodec


class VmdRotation:
    """提供纯数值的三维方向和四元数运算。"""

    @staticmethod
    def unit_vector(vector: Vec3) -> Vec3:
        """将有限且非零的向量单位化。"""
        VmdFrameCodec.validate_floats(vector, 3, "direction")
        x, y, z = vector
        length = hypot(x, y, z)
        if length == 0:
            raise VmdEncodingError("方向向量长度为零")
        return x / length, y / length, z / length

    @staticmethod
    def unit(rotation: Quaternion) -> Quaternion:
        """将有限且非零的 xyzw 四元数单位化。"""
        VmdFrameCodec.validate_rotation(rotation)
        x, y, z, w = rotation
        length = hypot(x, y, z, w)
        return x / length, y / length, z / length, w / length

    @staticmethod
    def multiply(left: Quaternion, right: Quaternion) -> Quaternion:
        """先应用右旋转，再应用左旋转。"""
        x, y, z, w = left
        a, b, c, d = right
        return (
            w * a + x * d + y * c - z * b,
            w * b - x * c + y * d + z * a,
            w * c + x * b - y * a + z * d,
            w * d - x * a - y * b - z * c,
        )

    @staticmethod
    def conjugate(rotation: Quaternion) -> Quaternion:
        """返回单位四元数的逆旋转。"""
        x, y, z, w = rotation
        return -x, -y, -z, w

    @classmethod
    def rotate(cls, rotation: Quaternion, vector: Vec3) -> Vec3:
        """以单位四元数旋转向量。"""
        x, y, z, _ = cls.multiply(
            cls.multiply(rotation, (*vector, 0.0)), cls.conjugate(rotation)
        )
        return x, y, z

    @classmethod
    def between(cls, first: Vec3, second: Vec3) -> Quaternion:
        """返回把第一个方向转到第二个方向的最短旋转。"""
        ux, uy, uz = cls.unit_vector(first)
        vx, vy, vz = cls.unit_vector(second)
        dot = ux * vx + uy * vy + uz * vz
        if dot <= -1 + 1e-12:
            # 正对反向时以确定性的正交向量选定旋转轴。
            ax, ay, az = (0.0, uz, -uy) if abs(ux) < 0.9 else (-uz, 0.0, ux)
            return (*cls.unit_vector((ax, ay, az)), 0.0)
        return cls.unit(
            (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx, 1 + dot)
        )

    @classmethod
    def slerp(cls, left: Quaternion, right: Quaternion, weight: float) -> Quaternion:
        """沿最短弧球面插值，对接近方向使用单位化的线性插值。"""
        a, b, c, d = cls.unit(left)
        x, y, z, w = cls.unit(right)
        dot = a * x + b * y + c * z + d * w
        if dot < 0:
            x, y, z, w, dot = -x, -y, -z, -w, -dot
        if dot > 0.9995:
            low, high = 1 - weight, weight
        else:
            angle = acos(dot)
            divisor = sin(angle)
            low, high = (
                sin((1 - weight) * angle) / divisor,
                sin(weight * angle) / divisor,
            )
        return cls.unit(
            (
                a * low + x * high,
                b * low + y * high,
                c * low + z * high,
                d * low + w * high,
            )
        )
