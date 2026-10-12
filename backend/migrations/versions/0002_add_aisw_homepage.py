from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    # Official URL supplied by the project owner; preserve the double dot in the path.
    op.get_bind().exec_driver_sql("""
        INSERT INTO official_links
            (title, canonical_url, link_type, aliases, description, category)
        VALUES (
            '한신대학교 AI·SW학 홈페이지',
            'https://www.hs.ac.kr/aisw/index..do',
            'HOMEPAGE',
            ARRAY['AI·SW학', 'AISW학', 'AISW', 'AI·SW', 'AI SW학', 'AI SW',
                  'AI/SW학', 'AI/SW', '한신대 AISW학', '한신대학교 AISW학',
                  '한신대 AI·SW학', '한신대학교 AI·SW학', '한신대 AISW',
                  '한신대학교 AISW'],
            '한신대학교 AI·SW학 공식 홈페이지',
            '학과'
        )
        ON CONFLICT (canonical_url) DO NOTHING
    """)


def downgrade():
    raise RuntimeError("Destructive data downgrade is not supported; restore an explicit backup")
