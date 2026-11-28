// Онбординг: 3 слайда + пропуск.
import React, { useRef, useState } from 'react';
import { Image, ScrollView, StyleSheet, Text, TouchableOpacity, View, useWindowDimensions } from 'react-native';
import { colors, radius, spacing } from '../theme';
import { Button } from '../components/ui';
import { markOnboardingSeen } from '../storage';

const SLIDES = [
  {
    icon: '💬',
    title: 'Два чата',
    text: 'Чат «Юрист» отвечает строго по закону с ссылками на статьи и судебную практику. Обычный чат — для быстрых вопросов и объяснений простыми словами.',
  },
  {
    icon: '📚',
    title: 'Проверенные источники',
    text: 'Ответы опираются только на официальные источники: pravo.gov.ru, сайты Верховного и Конституционного судов, ведомств. Форумы и блоги не используются.',
  },
  {
    icon: '📄',
    title: 'Договоры как файлы',
    text: 'Соберите договор по анкете за пару минут и скачайте готовый файл DOCX или PDF. Более 170 шаблонов: бизнес, работа, недвижимость, семья, иски и претензии.',
  },
];

export default function OnboardingScreen({ onDone }: { onDone: () => void }) {
  const [index, setIndex] = useState(0);
  const { width } = useWindowDimensions();
  const scrollRef = useRef<React.ElementRef<typeof ScrollView> | null>(null);

  const finish = async () => {
    await markOnboardingSeen();
    onDone();
  };

  const next = () => {
    if (index >= SLIDES.length - 1) {
      void finish();
      return;
    }
    const nextIndex = index + 1;
    setIndex(nextIndex);
    scrollRef.current?.scrollTo({ x: nextIndex * width, animated: true });
  };

  return (
    <View style={styles.root}>
      <View style={styles.header}>
        <Image source={require('../../assets/logo.webp')} style={styles.logo} resizeMode="contain" />
        <Text style={styles.brand}>LawyerAI</Text>
        <TouchableOpacity onPress={finish} hitSlop={12}>
          <Text style={styles.skip}>Пропустить</Text>
        </TouchableOpacity>
      </View>

      <ScrollView
        ref={scrollRef}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        onMomentumScrollEnd={(e) => {
          const i = Math.round(e.nativeEvent.contentOffset.x / e.nativeEvent.layoutMeasurement.width);
          setIndex(i);
        }}>
        {SLIDES.map((slide) => (
          <View key={slide.title} style={[styles.slide, { width }]}>
            <Text style={styles.icon}>{slide.icon}</Text>
            <Text style={styles.title}>{slide.title}</Text>
            <Text style={styles.text}>{slide.text}</Text>
          </View>
        ))}
      </ScrollView>

      <View style={styles.dots}>
        {SLIDES.map((_, i) => (
          <View key={i} style={[styles.dot, i === index && styles.dotActive]} />
        ))}
      </View>

      <View style={styles.footer}>
        <Button title={index === SLIDES.length - 1 ? 'Начать' : 'Дальше'} onPress={next} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg, paddingTop: 56 },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    marginBottom: spacing.xl,
  },
  logo: { width: 44, height: 44, borderRadius: radius.md },
  brand: { fontSize: 24, fontWeight: '700', color: colors.text, marginLeft: spacing.md, flex: 1 },
  skip: { fontSize: 15, color: colors.accent, fontWeight: '600' },
  slide: { paddingHorizontal: spacing.xl, alignItems: 'center', justifyContent: 'center' },
  icon: { fontSize: 64, marginBottom: spacing.xl },
  title: { fontSize: 24, fontWeight: '700', color: colors.text, marginBottom: spacing.md, textAlign: 'center' },
  text: { fontSize: 16, color: colors.secondary, lineHeight: 24, textAlign: 'center' },
  dots: { flexDirection: 'row', justifyContent: 'center', marginBottom: spacing.lg },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.border, marginHorizontal: 4 },
  dotActive: { backgroundColor: colors.accent, width: 24 },
  footer: { paddingHorizontal: spacing.lg, paddingBottom: spacing.xxl },
});
