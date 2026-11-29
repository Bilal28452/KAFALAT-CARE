from django.db import migrations


WEEKLY_MENU = (
    ('monday', 'breakfast', 'Scrambled egg, whole-wheat roti, banana, milk'),
    ('monday', 'lunch', 'Chicken and mixed vegetable pulao, cucumber and tomato salad, plain yogurt'),
    ('monday', 'dinner', 'Masoor dal, whole-wheat roti, cooked seasonal vegetables'),
    ('monday', 'snack', 'Guava or seasonal fruit, plain yogurt'),
    ('tuesday', 'breakfast', 'Oats porridge prepared with milk, apple, boiled egg'),
    ('tuesday', 'lunch', 'Chicken qeema with peas, whole-wheat roti, carrot and cucumber'),
    ('tuesday', 'dinner', 'Chana dal, rice, spinach or seasonal greens'),
    ('tuesday', 'snack', 'Banana and plain yogurt'),
    ('wednesday', 'breakfast', 'Spinach and tomato omelette, whole-wheat roti, seasonal fruit, milk'),
    ('wednesday', 'lunch', 'Chicken curry, whole-wheat roti, mixed vegetables, cucumber salad'),
    ('wednesday', 'dinner', 'Moong dal and vegetable khichri, plain yogurt'),
    ('wednesday', 'snack', 'Seasonal fruit and milk'),
    ('thursday', 'breakfast', 'Besan chilla with tomato, plain yogurt, orange'),
    ('thursday', 'lunch', 'Chana pulao, cucumber raita, cooked seasonal vegetables'),
    ('thursday', 'dinner', 'Chicken and vegetable stew, whole-wheat roti'),
    ('thursday', 'snack', 'Apple or guava, plain yogurt'),
    ('friday', 'breakfast', 'Whole-wheat roti, egg bhurji, seasonal fruit, milk'),
    ('friday', 'lunch', 'Chicken and potato curry, whole-wheat roti, cooked green vegetables'),
    ('friday', 'dinner', 'Masoor dal, rice, mixed vegetable sabzi, plain yogurt'),
    ('friday', 'snack', 'Banana or other seasonal fruit'),
    ('saturday', 'breakfast', 'Light-oil paratha, boiled egg, plain yogurt, seasonal fruit'),
    ('saturday', 'lunch', 'Rajma with rice, cucumber and tomato salad, plain yogurt'),
    ('saturday', 'dinner', 'Chicken and vegetable soup, whole-wheat roti'),
    ('saturday', 'snack', 'Seasonal fruit and milk'),
    ('sunday', 'breakfast', 'Milk porridge, boiled egg, seasonal fruit'),
    ('sunday', 'lunch', 'Mild chicken and vegetable biryani, raita, cucumber salad'),
    ('sunday', 'dinner', 'Moong dal, whole-wheat roti, cooked seasonal vegetables'),
    ('sunday', 'snack', 'Fruit chaat prepared with washed, age-safe fruit, plain yogurt'),
)

MENU_NOTES = (
    "Check the child's recorded allergies, dietary restrictions, and care plan. "
    'Use age-appropriate portions and textures, prepare food safely, and provide drinking water.'
)


def seed_missing_meals(apps, schema_editor):
    MealSchedule = apps.get_model('meals', 'MealSchedule')
    manager = MealSchedule.objects.using(schema_editor.connection.alias)
    for day, meal_type, food_items in WEEKLY_MENU:
        manager.get_or_create(
            day=day,
            meal_type=meal_type,
            defaults={
                'food_items': food_items,
                'nutritional_notes': MENU_NOTES,
                'is_active': True,
            },
        )


class Migration(migrations.Migration):
    dependencies = [('meals', '0001_initial')]

    operations = [migrations.RunPython(seed_missing_meals, migrations.RunPython.noop)]
