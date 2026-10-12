from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    # Official URLs supplied by the project owner; preserve the LMS fragment.
    op.get_bind().exec_driver_sql("""
        INSERT INTO official_links
            (title, canonical_url, link_type, aliases, description, category)
        VALUES
            ('한신대학교 이러닝센터 (LMS)',
             'https://lms.hs.ac.kr/main/MainView.dunet#main', 'HOMEPAGE',
             ARRAY['이러닝센터', '이러닝', 'LMS', 'e-learning', 'elearning',
                   '한신대 이러닝센터', '한신대학교 이러닝센터',
                   '한신대 이러닝', '한신대학교 이러닝', '한신대 LMS', '한신대학교 LMS'],
             '한신대학교 이러닝센터(LMS) 공식 홈페이지', '학습시스템'),
            ('한신대학교 종합정보시스템',
             'https://hsctis.hs.ac.kr/app-nexa/index.html', 'HOMEPAGE',
             ARRAY['종합정보시스템', '종합정보', '종정시', 'HSCTIS',
                   '한신대 종합정보시스템', '한신대학교 종합정보시스템',
                   '한신대 종합정보', '한신대학교 종합정보', '한신대 종정시'],
             '한신대학교 종합정보시스템 공식 홈페이지', '행정시스템'),
            ('한신대학교 컴퓨터공학부 홈페이지',
             'https://www.hs.ac.kr/sce/index.do', 'HOMEPAGE',
             ARRAY['컴퓨터공학부', '컴퓨터공학', '컴공', '컴공부',
                   '한신대 컴퓨터공학부', '한신대학교 컴퓨터공학부',
                   '한신대 컴공', '한신대학교 컴공'],
             '한신대학교 컴퓨터공학부 공식 홈페이지', '학과')
        ON CONFLICT (canonical_url) DO NOTHING
    """)


def downgrade():
    raise RuntimeError("Destructive data downgrade is not supported; restore an explicit backup")
