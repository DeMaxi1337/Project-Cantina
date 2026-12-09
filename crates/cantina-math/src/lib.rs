//! Pure deterministic math primitives for incremental Stage 2 porting.

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Vec2 {
    pub x: f32,
    pub y: f32,
}

impl Vec2 {
    pub const ZERO: Self = Self { x: 0.0, y: 0.0 };

    pub const fn new(x: f32, y: f32) -> Self {
        Self { x, y }
    }

    pub fn dot(self, other: Self) -> f32 {
        self.x * other.x + self.y * other.y
    }

    pub fn len_sq(self) -> f32 {
        self.dot(self)
    }

    pub fn clamp_bounds(self, min_x: f32, max_x: f32, min_y: f32, max_y: f32) -> Self {
        Self {
            x: self.x.clamp(min_x, max_x),
            y: self.y.clamp(min_y, max_y),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::Vec2;

    #[test]
    fn vec2_dot_and_clamp_are_exact() {
        let v = Vec2::new(3.0, 4.0);
        assert_eq!(v.len_sq(), 25.0);
        assert_eq!(v.clamp_bounds(-1.0, 1.0, -2.0, 2.0), Vec2::new(1.0, 2.0));
    }
}
